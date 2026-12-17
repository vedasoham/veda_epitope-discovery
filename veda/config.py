import sys
import os
import json
import time
import tempfile
import threading
import contextlib
try:
    import fcntl
except ImportError:          # not POSIX; the cross-process guard degrades
    fcntl = None
from pathlib import Path
from datetime import datetime

# --- PATCH: Python 3.7 Compatibility for BioLib ---
if sys.version_info[:2] < (3, 8):
    import typing
    try:
        from typing_extensions import TypedDict
        if not hasattr(typing, "TypedDict"):
            typing.TypedDict = TypedDict
    except ImportError:
        print("⚠️ WARNING: 'typing_extensions' not found. BioLib may fail on Python 3.7.")

# =============================================================================
# 1. DIRECTORY STRUCTURE
# =============================================================================

# BASE_DIR is the directory config.py lives in: the veda package.
#
# RELAYERED IN THE PORT. In the Streamlit tree this was src/, with the
# backend a subpackage at src/backend/ and the UI modules beside it. Here
# there is no UI to sit beside, so the package is flat: what was
# src/backend/x.py is veda/x.py. The two paths below are the only ones that
# cared, and they cared for a reason -- WORKERS_DIR is used to build a
# command line for a *different interpreter*, so a wrong value here does not
# fail at import. It fails minutes later as a worker that will not start.
BASE_DIR = Path(__file__).parent.resolve()

# PROJECT_ROOT is one level up: the repository root.
PROJECT_ROOT = BASE_DIR.parent

# --- UI Resources ---
#
# There was an APP_DIR here, `BASE_DIR / "app"`, left over from the
# Streamlit layout where the pages lived in a package of that name. The
# React client builds to web/dist/ instead, so the folder has not existed
# for the whole life of this tree: `check_paths` printed it and then
# warned that it was missing, every single time it ran.
#
# Its comment claimed the installer and veda-doctor read it. They do not.
# They read the shell variable VEDA_APP_DIR, which the launcher sets to
# the checkout root, and `app_dir` in veda_paths.json, which means the
# same thing. Neither has ever been this constant, and nothing in Python
# imported it.
#
# What is worth checking at this point is WEB_DIST, below: that one is
# read at run time to serve the client, and an unbuilt bundle is a real
# and recoverable fault.

# Where `npm run build` leaves the client. The API serves it in production,
# which is what makes the client's API base the string "/api" in development
# and in a packaged build alike -- there is no environment switch to get
# wrong, because there is no second origin.
#
# VEDA_WEB_DIST overrides it. An installed copy of this package may sit in a
# site-packages directory with no `web/` beside it, and the launcher knows
# where the bundle went; this module should not have to guess.
WEB_DIST = Path(os.environ.get("VEDA_WEB_DIST")
                or PROJECT_ROOT / "web" / "dist")

# --- Data Storage ---
#
# IN THE TREE, at PROJECT_ROOT/"data", which is where the Streamlit tree
# keeps runs and is where this one keeps them too. Projects VEDA makes for
# itself go in `data/projects/<slug>/`.
#
# This was briefly moved to ~/VEDA and moved back on the owner's decision, so
# the argument against is written down rather than rediscovered:
#
#   * `git clean -xdf` deletes it. It is gitignored, which is what keeps
#     research data out of the repository, and `clean -x` removes ignored
#     files. Everything in there is somebody's run output.
#   * Two checkouts on one machine are two data directories, while the
#     project registry in $VEDA_HOME is shared -- so the second checkout
#     lists projects whose folders are in the first.
#   * An installed copy of this package sits in site-packages, where
#     PROJECT_ROOT is not somewhere a user's results can go at all. There is
#     no silent fallback for that: `projects.create` fails with a message
#     naming the folder and $VEDA_DATA_DIR, because data landing somewhere
#     other than where the page said it would is worse than a refusal.
#
# $VEDA_DATA_DIR moves it, and is the answer to all three: a lab machine that
# keeps research data on a second disk or a share sets it once, and every
# project VEDA makes lands there.
#
# Functions rather than the module constants they replace, so the
# environment is read at call time: a test, and a user, can change
# $VEDA_DATA_DIR without re-importing this module. The constants they
# replace -- DATA_DIR, PROJECTS_DIR, RESULTS_DIR -- had no reader anywhere in
# this tree, which is how `RESULTS_DIR` came to promise a top-level
# `data/results/` that nothing has ever written to.

def data_root():
    """Where VEDA puts data it creates on the user's behalf.

    `$VEDA_DATA_DIR`, or `data/` in this checkout. Not created here:
    whoever is about to write into it creates it, so merely importing
    config or drawing a page never makes a folder.
    """
    return Path(os.environ.get("VEDA_DATA_DIR") or (PROJECT_ROOT / "data"))


def projects_root():
    """Where a project folder VEDA makes itself goes: `<data root>/projects`.

    A new project is `<data root>/projects/<slug>/`, and the results it
    collects land in `results/` inside that -- see
    `projects.RESULTS_SUBDIR`. There is deliberately no top-level
    `results/` beside `projects/`: results belong to the project that
    produced them, and a shared folder would make two runs of the same
    pipeline overwrite each other's answers, which is the bug a project is.
    """
    return data_root() / "projects"


# --- Backend Code ---
BACKEND_DIR = BASE_DIR
WORKERS_DIR = BASE_DIR / "workers"

# =============================================================================
# 2. TOOL ENVIRONMENTS ("The Specialists")
# =============================================================================

# [DeepTMHMM]
# The Python executable inside the environment that has 'biolib' installed.
# install.sh creates it as veda-tmhmm (Python 3.9); there is no need to make
# one by hand. Note this env deliberately has no numpy -- see SEQ2LOGO_PYTHON.
# Interpreter paths are machine-specific, so they are not hardcoded here.
# install.sh writes them to veda_paths.json; this block reads that file and
# falls back to the legacy Anaconda layout, then to the running interpreter,
# so the app still starts on a machine that was set up by hand.
#
# Regenerate the file with:  ./install.sh --only configure
# Inspect it with:          veda paths

#: $VEDA_HOME comes before ~/.veda so a side-by-side install is read
#: correctly. The installer supports one by design -- VEDA_HOME=~/.veda-test
#: builds its own environments and a `veda-test` command, deliberately not
#: clobbering a working install -- and the launcher exports VEDA_HOME. Until
#: this line it was not enough: the trial command started, and then this
#: module read the REAL install's veda_paths.json and ran every tool out of
#: the environments the trial was meant to leave alone.
_PATHS_FILE_CANDIDATES = [
    Path(os.environ["VEDA_PATHS"]) if os.environ.get("VEDA_PATHS") else None,
    PROJECT_ROOT / "veda_paths.json",
    (Path(os.environ["VEDA_HOME"]) / "veda_paths.json"
     if os.environ.get("VEDA_HOME") else None),
    Path.home() / ".veda" / "veda_paths.json",
]


def _load_veda_paths():
    """Return the installer-generated path map, or {} if it is absent."""
    for candidate in _PATHS_FILE_CANDIDATES:
        if candidate is None or not candidate.is_file():
            continue
        try:
            with open(candidate, "r") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                data.setdefault("_source", str(candidate))
                return data
        except (json.JSONDecodeError, OSError) as exc:
            print(f"⚠️ WARNING: could not read {candidate}: {exc}")
    return {}


VEDA_PATHS = _load_veda_paths()
VEDA_PATHS_SOURCE = VEDA_PATHS.get("_source")
VEDA_HOME = Path(VEDA_PATHS.get("veda_home") or (Path.home() / ".veda"))


def _resolve_python(key, legacy_env_name, fallback=None):
    """Pick an interpreter: veda_paths.json, then legacy conda env, then fallback."""
    configured = (VEDA_PATHS.get("python") or {}).get(key)
    if configured and Path(configured).exists():
        return str(configured)

    # Pre-installer layout: a named env under the user's Anaconda install.
    legacy = Path.home() / "anaconda3" / "envs" / legacy_env_name / "bin" / "python"
    if legacy.exists():
        return str(legacy)

    return fallback or sys.executable


def _resolve_bin(key, default=None):
    """Look up a helper binary recorded by the installer."""
    configured = (VEDA_PATHS.get("bin") or {}).get(key)
    if configured and Path(configured).exists():
        return str(configured)
    return default


# [DeepTMHMM] Python with 'biolib' installed  (installer env: veda-tmhmm)
TMHMM_PYTHON = _resolve_python("tmhmm", "deeptmhmm")

# DeepTMHMM is driven out-of-process, by TMHMM_PYTHON rather than the UI
# interpreter, because biolib belongs to veda-tmhmm. See
# backend.pipeline.run_deeptmhmm().
#
#   tmhmm_worker.py        both modes. pybiolib's own machine= argument is the
#                          only difference between them: "" runs the app on
#                          BioLib's hardware, "local" runs the identical image
#                          under the local Docker daemon. The worker sends no
#                          --outdir to the app's CLI and runs blocking, which
#                          is what fixed the 404s an earlier in-process
#                          implementation hit on result download.
#                          Note the worker re-checks Docker itself, so a wrong
#                          answer from the interface's probe costs a caption,
#                          not a bad run.
#   tmhmm_local_worker.py  superseded; see the note in the file itself. It
#                          drives Docker by hand and does still run, but it
#                          cannot obtain its own image (it names one published
#                          version by ID), and its summary omits zero-count
#                          region types. Nothing references it.
TMHMM_WORKER_SCRIPT = WORKERS_DIR / "tmhmm_worker.py"
TMHMM_LOCAL_WORKER_SCRIPT = WORKERS_DIR / "tmhmm_local_worker.py"

# Advisory only, for the interface's "this run will download ~7.7 GB" hint.
# biolib names the images it pulls after the app's UUID rather than after the
# app, so there is nothing human-readable to match on; this is DeepTMHMM's.
# Nothing depends on it being right -- a miss just means the hint is not shown.
TMHMM_LOCAL_IMAGE_PREFIX = "biolib.com/app-8eca694a-fe5f-429d-836e-cde55d3341de"

# TMHMM_STANDALONE_SCRIPT stood here, naming a "sidecar" script
# (veda/tmhmm_runner.py) for proteins.Experiment.run_deeptmhmm. In veda_git the
# constant was referenced but never defined, so that method raised
# AttributeError on the line building its command -- it had never run. Nothing
# in the interface reached it, which is why that went unnoticed. The method,
# the class around it and the sidecar script are all deleted; DeepTMHMM runs
# through TMHMM_WORKER_SCRIPT above, which also fixed the result-download 404s
# the sidecar's --outdir call hit.

# [Shared Tool Environment] AlgPred2 and ToxinPred2, on scikit-learn 1.2.x.
# Also owns blastp: the workers look for BLAST at Path(TOOL_PYTHON).parent,
# including the workers whose own interpreter lives elsewhere.
# (installer env: veda-tools)
TOOL_PYTHON = _resolve_python("tools", "algpred2")

# [IFNEpitope Environment] kept separate so its sklearn pin can move
# independently of the other predictors.  (installer env: veda-ifn)
IFNEPITOPE_PYTHON = _resolve_python("ifn", "iel_final", fallback=TOOL_PYTHON)

# [IL2Pred Environment] IL2Pred cannot share TOOL_PYTHON. Its models are
# pickled by scikit-learn 1.5.2 and need >= 1.3, while AlgPred2's (0.19.2) and
# ToxinPred2's (0.22) need < 1.3 -- scikit-learn 1.3 changed the decision-tree
# node struct, so the two groups are mutually exclusive. A wrong version here
# is silent until prediction time: the script imports and prints help, then
# fails with "node array from the pickle has an incompatible dtype".
# (installer env: veda-il2 -- see installer/envs/veda-il2.yml)
IL2PRED_PYTHON = _resolve_python("il2", "il2pred", fallback=TOOL_PYTHON)

# [UI Environment] the interpreter running the API server. Recorded for the
# doctor and for workers that need to re-enter the UI env.
UI_PYTHON = _resolve_python("ui", "arpita_pipeline")

# Helper binaries located by the installer.
BLASTP_BIN = _resolve_bin("blastp", str(Path(TOOL_PYTHON).parent / "blastp"))
MAKEBLASTDB_BIN = _resolve_bin("makeblastdb", str(Path(TOOL_PYTHON).parent / "makeblastdb"))


def _deeploc_fallback():
    """Where DeepLoc2's console script is when the installer did not say.

    On this machine veda_paths.json records ``"deeploc2": ""`` even though
    the script exists at ``$VEDA_HOME/mamba/envs/veda-ui/bin/deeploc2`` --
    the configure stage probes with a PATH lookup, and DeepLoc2 is installed
    into the UI environment after that probe runs. The bare name then works
    only when something has already put veda-ui/bin on PATH, which the
    launcher does and a development server does not. That is the whole of
    why step 5 "could not be run here" in Phase 3.

    So: look beside the UI interpreter, which is where pip put it, and keep
    the bare name as the last resort rather than the only one.
    """
    beside = Path(UI_PYTHON).parent / "deeploc2"
    return str(beside) if beside.exists() else "deeploc2"


DEEPLOC_BIN = _resolve_bin("deeploc2", _deeploc_fallback())

# Scratch space for the DTU tools, which write large temporary files.
TOOL_TMPDIR = Path(VEDA_PATHS.get("tmpdir") or (VEDA_HOME / "tmp"))


#: Environment variables that must not reach a tool subprocess.
#:
#: This is the same list the launcher unsets for the whole process tree
#: (``VEDA_SCRUB_VARS``, defined once in the installer's probe stage and
#: expanded into the generated launcher). It is repeated here, rather than
#: imported, because the server and the installer are separate deliverables
#: and neither may reach into the other at runtime -- but the two lists have
#: to agree, so a change to one is a change to both.
#:
#: Why each is hostile, in one line each:
#:
#:   PYTHONPATH            prepended to sys.path ahead of the environment --
#:                         the most common way an env imports someone else's
#:                         packages. veda-tmhmm's biolib is the live case.
#:   PYTHONHOME            relocates the stdlib; a wrong value breaks startup.
#:   PYTHONSTARTUP         runs arbitrary code in interactive interpreters.
#:   PYTHONUSERBASE        moves the --user tree PYTHONNOUSERSITE ignores.
#:   PYTHONWARNINGS        can turn a warning into an error inside a worker.
#:   CONDA_*, _CE_*        several tools read CONDA_PREFIX as "the active
#:                         environment" and resolve siblings relative to it.
#:   PERL5LIB              GibbsCluster and MERCI are Perl. An Anaconda
#:                         PERL5LIB makes the system perl load Anaconda's
#:                         modules.
#:   PERL_MM_OPT/PERL_MB_OPT  force install prefixes onto Perl builds.
#:   SSL_CERT_FILE, SSL_CERT_DIR, REQUESTS_CA_BUNDLE, CURL_CA_BUNDLE
#:                         if these point into Anaconda's cacert.pem, every
#:                         HTTPS call from a worker depends on Anaconda
#:                         staying where it is. Each env ships its own
#:                         certifi; let it use it.
#:   PIP_USER, PIP_TARGET, PIP_PREFIX, PIP_REQUIRE_VIRTUALENV
#:                         redirect or refuse installs. DeepTMHMM's local
#:                         mode and biolib both pip-install at run time.
#:
#: LD_LIBRARY_PATH is deliberately absent: the launcher filters it rather
#: than unsetting it, because a user may legitimately need entries in it,
#: and filtering needs to know the install's own prefixes.
SCRUB_VARS = (
    "PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PYTHONUSERBASE",
    "PYTHONWARNINGS",
    "CONDA_PREFIX", "CONDA_DEFAULT_ENV", "CONDA_SHLVL",
    "CONDA_PROMPT_MODIFIER", "CONDA_PYTHON_EXE", "CONDA_EXE",
    "_CE_CONDA", "_CE_M",
    "PERL5LIB", "PERL_MM_OPT", "PERL_MB_OPT",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE",
    "PIP_USER", "PIP_TARGET", "PIP_PREFIX", "PIP_REQUIRE_VIRTUALENV",
)


def tool_env(interpreter=None, **extra):
    """The environment a tool subprocess must be started with.

    MEASURED, not defensive. A conda environment still reads
    ``~/.local/lib/pythonX.Y/site-packages``, and that directory comes BEFORE
    the environment's own site-packages on ``sys.path``. On the machine this
    was written on, ``~/.local`` holds 659 packages -- including scikit-learn
    1.7.2, numpy 1.26.4, biopython 1.84 and joblib -- so without the guard
    below:

        $ $VEDA_HOME/mamba/envs/veda-ifn/bin/python -c "import sklearn; ..."
        1.7.2   ~/.local/lib/python3.10/site-packages/sklearn/__init__.py
        $ PYTHONNOUSERSITE=1 ... same command
        1.2.2   .../envs/veda-ifn/lib/python3.10/site-packages/sklearn

    The environment is pinned to 1.2.x for a reason: IFNEpitope2's forests
    record ``_sklearn_version`` 0.24.1 and scikit-learn 1.3 changed the
    decision-tree node struct, so 1.7.2 cannot unpickle them at all --
    "node array from the pickle has an incompatible dtype". The tool runs,
    writes nothing, and reports a one-line error.

    The launcher exports ``PYTHONNOUSERSITE=1`` for the whole process tree,
    so an installed VEDA is already correct. This function is what makes a
    development server correct too -- ``uvicorn`` started by hand inherits a
    plain shell environment, and every tool it spawns then resolves imports
    out of ``~/.local``. That is not a crash in the general case: it is the
    same tool running against different library versions, which is the worst
    shape a bug can take in a pipeline whose output is a result.

    ``SCRUB_VARS`` go the same way and for the same reason.

    ``interpreter`` puts that interpreter's own ``bin/`` first on PATH.
    Several of the Raghava-lab scripts spawn a bare ``python3`` for feature
    generation instead of reusing ``sys.executable`` (il4pred2.py does it
    explicitly), and the same PATH is where they find ``blastp``.

    ``extra`` is applied last, so a caller can still set TMPDIR, NMHOME or
    GIBBS -- and can deliberately put back something this function removed.
    """
    env = os.environ.copy()
    for name in SCRUB_VARS:
        env.pop(name, None)
    env["PYTHONNOUSERSITE"] = "1"
    if interpreter:
        env["PATH"] = f"{Path(interpreter).parent}{os.pathsep}{env.get('PATH', '')}"
    env.update(extra)
    return env


def _resolve_tools_root():
    """Where the licensed tool payloads actually live.

    They are not in the repository -- resources/tools/.gitignore keeps them
    out, because NetMHCpan, NetMHCIIpan and GibbsCluster are licensed per
    user and must not be redistributed. The installer records the directory
    it unpacked them into as `tools_dir`.

    Until now these paths were built from PROJECT_ROOT instead, which meant
    the tools were only ever found when the app ran out of the very checkout
    the installer had been pointed at. Running a second checkout -- a branch,
    a clone, a copy you are testing a change in -- silently had no tools at
    all, while `veda paths` and `veda doctor` still reported them installed,
    because those read the installer's record and this did not.

    Honouring `tools_dir` is what the rest of this file already does for
    interpreters and helper binaries; the fallback keeps a hand-made layout,
    where the tools really do sit beside the code, working as before.
    """
    configured = VEDA_PATHS.get("tools_dir")
    if configured and Path(configured).is_dir():
        return Path(configured)
    return PROJECT_ROOT / "resources/tools"


#: Root of the tool payloads. See _resolve_tools_root for why this is not
#: simply PROJECT_ROOT / "resources/tools".
TOOLS_ROOT = _resolve_tools_root()

# [Vaxign-ML]
# The Docker image, as recorded by the installer (it pulls this same tag).
# vaxign_worker.py reads this constant now; it used to carry a second copy of
# the tag, so changing the image here moved the bacterial path and left the
# other one behind. proteins.py had a third, different one
# ("teambbb/vaxign-ml"), inside the dead Experiment class now deleted.
# VaxignML.sh, which the bacterial path still goes through, holds a fourth:
# it lives in the installed tools directory rather than in this tree.
VAXIGN_IMAGE = (VEDA_PATHS.get("docker") or {}).get("vaxign_image") or "e4ong1031/vaxign-ml:latest"
DOCKER_AVAILABLE = bool((VEDA_PATHS.get("docker") or {}).get("available", False))
# Local installation paths
VAXIGN_DIR = TOOLS_ROOT / "Vaxign-ML-docker"
VAXIGN_SCRIPT = VAXIGN_DIR / "VaxignML.sh"
VAXIGN_PY = VAXIGN_DIR / "VaxignML.py"
# Where a model that did not ship inside the image lives. The stock
# bacteria and virus models are baked into the image at /app/model and are
# selected by name; anything trained here is a subdirectory of this one and
# is selected by passing the path to VaxignML.py's -s. The parasite and
# fungal models are the two that exist so far -- see
# <VAXIGN_DIR>/eukaryote-training/README.md for how they were built.
VAXIGN_MODEL_DIR = VAXIGN_DIR / "model"

# [NetMHCpan]
# Local installation paths
NETMHCPAN_DIR = TOOLS_ROOT / "netMHCpan-4.2"
NETMHCPAN_BIN = NETMHCPAN_DIR / "netMHCpan"

# [NetMHCIIpan]
# Local installation paths
NETMHCIIPAN_DIR = TOOLS_ROOT / "netMHCIIpan-4.3"
NETMHCIIPAN_BIN = NETMHCIIPAN_DIR / "Linux_x86_64/bin/NetMHCIIpan-4.3"

# [GibbsCluster]
# Local installation paths
GIBBSCLUSTER_DIR = TOOLS_ROOT / "gibbscluster-2.0"
GIBBSCLUSTER_SCRIPT = GIBBSCLUSTER_DIR / "GibbsCluster-2.0e_SA.pl"

# [Seq2Logo 2.2] Draws the motif logos for GibbsCluster's cores.
#
# No environment of its own: its entire third-party dependency is numpy
# (>= 1.19 per its readme), plus the system Ghostscript binary, and none of
# that conflicts with anything else -- unlike IL2Pred, which genuinely cannot
# share TOOL_PYTHON. It is named here anyway rather than left to
# sys.executable, because seq2logo_runner is imported in-process: run from the
# DeepTMHMM path, sys.executable would be veda-tmhmm, which has no numpy, and
# Seq2Logo would fail on `import numpy` with nothing to suggest the
# interpreter rather than the tool was wrong.
SEQ2LOGO_DIR = TOOLS_ROOT / "seq2logo-2.2"
SEQ2LOGO_SCRIPT = SEQ2LOGO_DIR / "Seq2Logo.py"
SEQ2LOGO_PYTHON = TOOL_PYTHON

# [AlgPred 2.0]
ALGPRED_DIR = TOOLS_ROOT / "algpred2"
ALGPRED_SCRIPT = ALGPRED_DIR / "algpred2.py"
ALGPRED_PYTHON = TOOL_PYTHON

# [ToxinPred 2.0]
TOXINPRED_DIR = TOOLS_ROOT / "toxinpred2"
TOXINPRED_SCRIPT = TOXINPRED_DIR / "toxinpred2.py"

# [IL2Pred]
IL2PRED_DIR = TOOLS_ROOT / "il2pred-main"
IL2PRED_SCRIPT = IL2PRED_DIR / "il2pred.py"

# [IL4Pred 2.0]
#
# Shares TOOL_PYTHON (veda-tools) rather than taking an env of its own: all six
# of its joblib models unpickle and predict on that env's scikit-learn 1.2.2
# (checked for every host/job pair), so the conflict that forces IL2Pred onto a
# separate interpreter does not apply here.
#
# The interpreter still matters, for a different reason. il4pred2.py's
# generate_features() shells out to a bare "python3" for its bundled Pfeature
# instead of reusing sys.executable, so whatever python3 comes first on PATH
# generates the features. On 3.13+ that fails inside Pfeature at
# csv.writer(delimiter='\n') -- accepted through 3.12, a ValueError from 3.13 --
# and il4pred2.py reports it only as "ERROR: Feature generation failed", naming
# neither the interpreter nor the real error. The worker therefore prepends
# Path(IL4PRED_PYTHON).parent to PATH; see backend/workers/il4pred_worker.py.
IL4PRED_DIR = TOOLS_ROOT / "il4pred2-main"
IL4PRED_SCRIPT = IL4PRED_DIR / "il4pred2.py"
IL4PRED_PYTHON = TOOL_PYTHON

# IL4Pred is trained on 9-22mers and enforces it in read_sequences(): one
# out-of-range peptide aborts the entire file with "Invalid sequence length N"
# and no output at all -- it does not skip the offending record the way the
# other predictors do. Callers must filter to this range first, which is why
# the UI step passes these to filter_fasta_by_length() instead of relying on
# its no-argument default.
IL4PRED_MIN_LEN = 9
IL4PRED_MAX_LEN = 22

# [IFNEpitope]
IFNEPITOPE_DIR = TOOLS_ROOT / "ifnepitope2-main"
IFNEPITOPE_SCRIPT = IFNEPITOPE_DIR / "ifnepitope2.py"

# [NetMHCpan Alleles]
NETMHCPAN_ALLELES = [
    "HLA-A01:01", "HLA-A01:02", "HLA-A01:03", "HLA-A01:06", "HLA-A01:07", "HLA-A01:08", "HLA-A01:09", "HLA-A01:10",
    "HLA-A01:12", "HLA-A01:13", "HLA-A01:14", "HLA-A01:17", "HLA-A01:19", "HLA-A01:20", "HLA-A01:21", "HLA-A01:23",
    "HLA-A01:24", "HLA-A01:25", "HLA-A01:26", "HLA-A01:28", "HLA-A01:29", "HLA-A01:30", "HLA-A01:32", "HLA-A01:33",
    "HLA-A01:35", "HLA-A01:36", "HLA-A01:37", "HLA-A01:38", "HLA-A01:39", "HLA-A01:40", "HLA-A01:41", "HLA-A01:42",
    "HLA-A01:43", "HLA-A01:44", "HLA-A01:45", "HLA-A01:46", "HLA-A01:47", "HLA-A01:48", "HLA-A01:49", "HLA-A01:50",
    "HLA-A01:51", "HLA-A01:54", "HLA-A01:55", "HLA-A01:58", "HLA-A01:59", "HLA-A01:60", "HLA-A01:61", "HLA-A01:62",
    "HLA-A01:63", "HLA-A01:64", "HLA-A01:65", "HLA-A01:66", "HLA-A02:01", "HLA-A02:02", "HLA-A02:03", "HLA-A02:04",
    "HLA-A02:05", "HLA-A02:06", "HLA-A02:07", "HLA-A02:08", "HLA-A02:09", "HLA-A02:10", "HLA-A02:11", "HLA-A02:12",
    "HLA-A02:13", "HLA-A02:14", "HLA-A02:16", "HLA-A02:17", "HLA-A02:18", "HLA-A02:19", "HLA-A02:20", "HLA-A02:21",
    "HLA-A02:22", "HLA-A02:24", "HLA-A02:25", "HLA-A02:26", "HLA-A02:27", "HLA-A02:28", "HLA-A02:29", "HLA-A02:30",
    "HLA-A02:31", "HLA-A02:33", "HLA-A02:34", "HLA-A02:35", "HLA-A02:36", "HLA-A02:37", "HLA-A02:38", "HLA-A02:39",
    "HLA-A02:40", "HLA-A02:41", "HLA-A02:42", "HLA-A02:44", "HLA-A02:45", "HLA-A02:46", "HLA-A02:47", "HLA-A02:48",
    "HLA-A02:49", "HLA-A02:50", "HLA-A02:51", "HLA-A02:52", "HLA-A02:54", "HLA-A02:55", "HLA-A02:56", "HLA-A02:57",
    "HLA-A02:58", "HLA-A02:59", "HLA-A02:60", "HLA-A02:61", "HLA-A02:62", "HLA-A02:63", "HLA-A02:64", "HLA-A02:65",
    "HLA-A02:66", "HLA-A02:67", "HLA-A02:68", "HLA-A02:69", "HLA-A02:70", "HLA-A02:71", "HLA-A02:72", "HLA-A02:73",
    "HLA-A02:74", "HLA-A02:75", "HLA-A02:76", "HLA-A02:77", "HLA-A02:78", "HLA-A02:79", "HLA-A02:80", "HLA-A02:81",
    "HLA-A02:84", "HLA-A02:85", "HLA-A02:86", "HLA-A02:87", "HLA-A02:89", "HLA-A02:90", "HLA-A02:91", "HLA-A02:92",
    "HLA-A02:93", "HLA-A02:95", "HLA-A02:96", "HLA-A02:97", "HLA-A02:99", "HLA-A02:101", "HLA-A02:102", "HLA-A02:103",
    "HLA-A02:104", "HLA-A02:105", "HLA-A02:106", "HLA-A02:107", "HLA-A02:108", "HLA-A02:109", "HLA-A02:110", "HLA-A02:111",
    "HLA-A02:112", "HLA-A02:114", "HLA-A02:115", "HLA-A02:116", "HLA-A02:117", "HLA-A02:118", "HLA-A02:119", "HLA-A02:120",
    "HLA-A02:121", "HLA-A02:122", "HLA-A02:123", "HLA-A02:124", "HLA-A02:126", "HLA-A02:127", "HLA-A02:128", "HLA-A02:129",
    "HLA-A02:130", "HLA-A02:131", "HLA-A02:132", "HLA-A02:133", "HLA-A02:134", "HLA-A02:135", "HLA-A02:136", "HLA-A02:137",
    "HLA-A02:138", "HLA-A02:139", "HLA-A02:140", "HLA-A02:141", "HLA-A02:142", "HLA-A02:143", "HLA-A02:144", "HLA-A02:145",
    "HLA-A02:146", "HLA-A02:147", "HLA-A02:148", "HLA-A02:149", "HLA-A02:150", "HLA-A02:151", "HLA-A02:152", "HLA-A02:153",
    "HLA-A02:154", "HLA-A02:155", "HLA-A02:156", "HLA-A02:157", "HLA-A02:158", "HLA-A02:159", "HLA-A02:160", "HLA-A02:161",
    "HLA-A02:162", "HLA-A02:163", "HLA-A02:164", "HLA-A02:165", "HLA-A02:166", "HLA-A02:167", "HLA-A02:168", "HLA-A02:169",
    "HLA-A02:170", "HLA-A02:171", "HLA-A02:172", "HLA-A02:173", "HLA-A02:174", "HLA-A02:175", "HLA-A02:176", "HLA-A02:177",
    "HLA-A02:178", "HLA-A02:179", "HLA-A02:180", "HLA-A02:181", "HLA-A02:182", "HLA-A02:183", "HLA-A02:184", "HLA-A02:185",
    "HLA-A02:186", "HLA-A02:187", "HLA-A02:188", "HLA-A02:189", "HLA-A02:190", "HLA-A02:191", "HLA-A02:192", "HLA-A02:193",
    "HLA-A02:194", "HLA-A02:195", "HLA-A02:196", "HLA-A02:197", "HLA-A02:198", "HLA-A02:199", "HLA-A02:200", "HLA-A02:201",
    "HLA-A02:202", "HLA-A02:203", "HLA-A02:204", "HLA-A02:205", "HLA-A02:206", "HLA-A02:207", "HLA-A02:208", "HLA-A02:209",
    "HLA-A02:210", "HLA-A02:211", "HLA-A02:212", "HLA-A02:213", "HLA-A02:214", "HLA-A02:215", "HLA-A02:216", "HLA-A02:217",
    "HLA-A02:218", "HLA-A02:219", "HLA-A02:220", "HLA-A02:221", "HLA-A02:224", "HLA-A02:228", "HLA-A02:229", "HLA-A02:230",
    "HLA-A02:231", "HLA-A02:232", "HLA-A02:233", "HLA-A02:234", "HLA-A02:235", "HLA-A02:236", "HLA-A02:237", "HLA-A02:238",
    "HLA-A02:239", "HLA-A02:240", "HLA-A02:241", "HLA-A02:242", "HLA-A02:243", "HLA-A02:244", "HLA-A02:245", "HLA-A02:246",
    "HLA-A02:247", "HLA-A02:248", "HLA-A02:249", "HLA-A02:251", "HLA-A02:252", "HLA-A02:253", "HLA-A02:254", "HLA-A02:255",
    "HLA-A02:256", "HLA-A02:257", "HLA-A02:258", "HLA-A02:259", "HLA-A02:260", "HLA-A02:261", "HLA-A02:262", "HLA-A02:263",
    "HLA-A02:264", "HLA-A02:265", "HLA-A02:266", "HLA-A03:01", "HLA-A03:02", "HLA-A03:04", "HLA-A03:05", "HLA-A03:06",
    "HLA-A03:07", "HLA-A03:08", "HLA-A03:09", "HLA-A03:10", "HLA-A03:12", "HLA-A03:13", "HLA-A03:14", "HLA-A03:15",
    "HLA-A03:16", "HLA-A03:17", "HLA-A03:18", "HLA-A03:19", "HLA-A03:20", "HLA-A03:22", "HLA-A03:23", "HLA-A03:24",
    "HLA-A03:25", "HLA-A03:26", "HLA-A03:27", "HLA-A03:28", "HLA-A03:29", "HLA-A03:30", "HLA-A03:31", "HLA-A03:32",
    "HLA-A03:33", "HLA-A03:34", "HLA-A03:35", "HLA-A03:37", "HLA-A03:38", "HLA-A03:39", "HLA-A03:40", "HLA-A03:41",
    "HLA-A03:42", "HLA-A03:43", "HLA-A03:44", "HLA-A03:45", "HLA-A03:46", "HLA-A03:47", "HLA-A03:48", "HLA-A03:49",
    "HLA-A03:50", "HLA-A03:51", "HLA-A03:52", "HLA-A03:53", "HLA-A03:54", "HLA-A03:55", "HLA-A03:56", "HLA-A03:57",
    "HLA-A03:58", "HLA-A03:59", "HLA-A03:60", "HLA-A03:61", "HLA-A03:62", "HLA-A03:63", "HLA-A03:64", "HLA-A03:65",
    "HLA-A03:66", "HLA-A03:67", "HLA-A03:70", "HLA-A03:71", "HLA-A03:72", "HLA-A03:73", "HLA-A03:74", "HLA-A03:75",
    "HLA-A03:76", "HLA-A03:77", "HLA-A03:78", "HLA-A03:79", "HLA-A03:80", "HLA-A03:81", "HLA-A03:82", "HLA-A11:01",
    "HLA-A11:02", "HLA-A11:03", "HLA-A11:04", "HLA-A11:05", "HLA-A11:06", "HLA-A11:07", "HLA-A11:08", "HLA-A11:09",
    "HLA-A11:10", "HLA-A11:11", "HLA-A11:12", "HLA-A11:13", "HLA-A11:14", "HLA-A11:15", "HLA-A11:16", "HLA-A11:17",
    "HLA-A11:18", "HLA-A11:19", "HLA-A11:20", "HLA-A11:22", "HLA-A11:23", "HLA-A11:24", "HLA-A11:25", "HLA-A11:26",
    "HLA-A11:27", "HLA-A11:29", "HLA-A11:30", "HLA-A11:31", "HLA-A11:32", "HLA-A11:33", "HLA-A11:34", "HLA-A11:35",
    "HLA-A11:36", "HLA-A11:37", "HLA-A11:38", "HLA-A11:39", "HLA-A11:40", "HLA-A11:41", "HLA-A11:42", "HLA-A11:43",
    "HLA-A11:44", "HLA-A11:45", "HLA-A11:46", "HLA-A11:47", "HLA-A11:48", "HLA-A11:49", "HLA-A11:51", "HLA-A11:53",
    "HLA-A11:54", "HLA-A11:55", "HLA-A11:56", "HLA-A11:57", "HLA-A11:58", "HLA-A11:59", "HLA-A11:60", "HLA-A11:61",
    "HLA-A11:62", "HLA-A11:63", "HLA-A11:64", "HLA-A23:01", "HLA-A23:02", "HLA-A23:03", "HLA-A23:04", "HLA-A23:05",
    "HLA-A23:06", "HLA-A23:09", "HLA-A23:10", "HLA-A23:12", "HLA-A23:13", "HLA-A23:14", "HLA-A23:15", "HLA-A23:16",
    "HLA-A23:17", "HLA-A23:18", "HLA-A23:20", "HLA-A23:21", "HLA-A23:22", "HLA-A23:23", "HLA-A23:24", "HLA-A23:25",
    "HLA-A23:26", "HLA-A24:02", "HLA-A24:03", "HLA-A24:04", "HLA-A24:05", "HLA-A24:06", "HLA-A24:07", "HLA-A24:08",
    "HLA-A24:10", "HLA-A24:13", "HLA-A24:14", "HLA-A24:15", "HLA-A24:17", "HLA-A24:18", "HLA-A24:19", "HLA-A24:20",
    "HLA-A24:21", "HLA-A24:22", "HLA-A24:23", "HLA-A24:24", "HLA-A24:25", "HLA-A24:26", "HLA-A24:27", "HLA-A24:28",
    "HLA-A24:29", "HLA-A24:30", "HLA-A24:31", "HLA-A24:32", "HLA-A24:33", "HLA-A24:34", "HLA-A24:35", "HLA-A24:37",
    "HLA-A24:38", "HLA-A24:39", "HLA-A24:41", "HLA-A24:42", "HLA-A24:43", "HLA-A24:44", "HLA-A24:46", "HLA-A24:47",
    "HLA-A24:49", "HLA-A24:50", "HLA-A24:51", "HLA-A24:52", "HLA-A24:53", "HLA-A24:54", "HLA-A24:55", "HLA-A24:56",
    "HLA-A24:57", "HLA-A24:58", "HLA-A24:59", "HLA-A24:61", "HLA-A24:62", "HLA-A24:63", "HLA-A24:64", "HLA-A24:66",
    "HLA-A24:67", "HLA-A24:68", "HLA-A24:69", "HLA-A24:70", "HLA-A24:71", "HLA-A24:72", "HLA-A24:73", "HLA-A24:74",
    "HLA-A24:75", "HLA-A24:76", "HLA-A24:77", "HLA-A24:78", "HLA-A24:79", "HLA-A24:80", "HLA-A24:81", "HLA-A24:82",
    "HLA-A24:85", "HLA-A24:87", "HLA-A24:88", "HLA-A24:89", "HLA-A24:91", "HLA-A24:92", "HLA-A24:93", "HLA-A24:94",
    "HLA-A24:95", "HLA-A24:96", "HLA-A24:97", "HLA-A24:98", "HLA-A24:99", "HLA-A24:100", "HLA-A24:101", "HLA-A24:102",
    "HLA-A24:103", "HLA-A24:104", "HLA-A24:105", "HLA-A24:106", "HLA-A24:107", "HLA-A24:108", "HLA-A24:109", "HLA-A24:110",
    "HLA-A24:111", "HLA-A24:112", "HLA-A24:113", "HLA-A24:114", "HLA-A24:115", "HLA-A24:116", "HLA-A24:117", "HLA-A24:118",
    "HLA-A24:119", "HLA-A24:120", "HLA-A24:121", "HLA-A24:122", "HLA-A24:123", "HLA-A24:124", "HLA-A24:125", "HLA-A24:126",
    "HLA-A24:127", "HLA-A24:128", "HLA-A24:129", "HLA-A24:130", "HLA-A24:131", "HLA-A24:133", "HLA-A24:134", "HLA-A24:135",
    "HLA-A24:136", "HLA-A24:137", "HLA-A24:138", "HLA-A24:139", "HLA-A24:140", "HLA-A24:141", "HLA-A24:142", "HLA-A24:143",
    "HLA-A24:144", "HLA-A25:01", "HLA-A25:02", "HLA-A25:03", "HLA-A25:04", "HLA-A25:05", "HLA-A25:06", "HLA-A25:07",
    "HLA-A25:08", "HLA-A25:09", "HLA-A25:10", "HLA-A25:11", "HLA-A25:13", "HLA-A26:01", "HLA-A26:02", "HLA-A26:03",
    "HLA-A26:04", "HLA-A26:05", "HLA-A26:06", "HLA-A26:07", "HLA-A26:08", "HLA-A26:09", "HLA-A26:10", "HLA-A26:12",
    "HLA-A26:13", "HLA-A26:14", "HLA-A26:15", "HLA-A26:16", "HLA-A26:17", "HLA-A26:18", "HLA-A26:19", "HLA-A26:20",
    "HLA-A26:21", "HLA-A26:22", "HLA-A26:23", "HLA-A26:24", "HLA-A26:26", "HLA-A26:27", "HLA-A26:28", "HLA-A26:29",
    "HLA-A26:30", "HLA-A26:31", "HLA-A26:32", "HLA-A26:33", "HLA-A26:34", "HLA-A26:35", "HLA-A26:36", "HLA-A26:37",
    "HLA-A26:38", "HLA-A26:39", "HLA-A26:40", "HLA-A26:41", "HLA-A26:42", "HLA-A26:43", "HLA-A26:45", "HLA-A26:46",
    "HLA-A26:47", "HLA-A26:48", "HLA-A26:49", "HLA-A26:50", "HLA-A29:01", "HLA-A29:02", "HLA-A29:03", "HLA-A29:04",
    "HLA-A29:05", "HLA-A29:06", "HLA-A29:07", "HLA-A29:09", "HLA-A29:10", "HLA-A29:11", "HLA-A29:12", "HLA-A29:13",
    "HLA-A29:14", "HLA-A29:15", "HLA-A29:16", "HLA-A29:17", "HLA-A29:18", "HLA-A29:19", "HLA-A29:20", "HLA-A29:21",
    "HLA-A29:22", "HLA-A30:01", "HLA-A30:02", "HLA-A30:03", "HLA-A30:04", "HLA-A30:06", "HLA-A30:07", "HLA-A30:08",
    "HLA-A30:09", "HLA-A30:10", "HLA-A30:11", "HLA-A30:12", "HLA-A30:13", "HLA-A30:15", "HLA-A30:16", "HLA-A30:17",
    "HLA-A30:18", "HLA-A30:19", "HLA-A30:20", "HLA-A30:22", "HLA-A30:23", "HLA-A30:24", "HLA-A30:25", "HLA-A30:26",
    "HLA-A30:28", "HLA-A30:29", "HLA-A30:30", "HLA-A30:31", "HLA-A30:32", "HLA-A30:33", "HLA-A30:34", "HLA-A30:35",
    "HLA-A30:36", "HLA-A30:37", "HLA-A30:38", "HLA-A30:39", "HLA-A30:40", "HLA-A30:41", "HLA-A31:01", "HLA-A31:02",
    "HLA-A31:03", "HLA-A31:04", "HLA-A31:05", "HLA-A31:06", "HLA-A31:07", "HLA-A31:08", "HLA-A31:09", "HLA-A31:10",
    "HLA-A31:11", "HLA-A31:12", "HLA-A31:13", "HLA-A31:15", "HLA-A31:16", "HLA-A31:17", "HLA-A31:18", "HLA-A31:19",
    "HLA-A31:20", "HLA-A31:21", "HLA-A31:22", "HLA-A31:23", "HLA-A31:24", "HLA-A31:25", "HLA-A31:26", "HLA-A31:27",
    "HLA-A31:28", "HLA-A31:29", "HLA-A31:30", "HLA-A31:31", "HLA-A31:32", "HLA-A31:33", "HLA-A31:34", "HLA-A31:35",
    "HLA-A31:36", "HLA-A31:37", "HLA-A32:01", "HLA-A32:02", "HLA-A32:03", "HLA-A32:04", "HLA-A32:05", "HLA-A32:06",
    "HLA-A32:07", "HLA-A32:08", "HLA-A32:09", "HLA-A32:10", "HLA-A32:12", "HLA-A32:13", "HLA-A32:14", "HLA-A32:15",
    "HLA-A32:16", "HLA-A32:17", "HLA-A32:18", "HLA-A32:20", "HLA-A32:21", "HLA-A32:22", "HLA-A32:23", "HLA-A32:24",
    "HLA-A32:25", "HLA-A33:01", "HLA-A33:03", "HLA-A33:04", "HLA-A33:05", "HLA-A33:06", "HLA-A33:07", "HLA-A33:08",
    "HLA-A33:09", "HLA-A33:10", "HLA-A33:11", "HLA-A33:12", "HLA-A33:13", "HLA-A33:14", "HLA-A33:15", "HLA-A33:16",
    "HLA-A33:17", "HLA-A33:18", "HLA-A33:19", "HLA-A33:20", "HLA-A33:21", "HLA-A33:22", "HLA-A33:23", "HLA-A33:24",
    "HLA-A33:25", "HLA-A33:26", "HLA-A33:27", "HLA-A33:28", "HLA-A33:29", "HLA-A33:30", "HLA-A33:31", "HLA-A34:01",
    "HLA-A34:02", "HLA-A34:03", "HLA-A34:04", "HLA-A34:05", "HLA-A34:06", "HLA-A34:07", "HLA-A34:08", "HLA-A36:01",
    "HLA-A36:02", "HLA-A36:03", "HLA-A36:04", "HLA-A36:05", "HLA-A43:01", "HLA-A66:01", "HLA-A66:02", "HLA-A66:03",
    "HLA-A66:04", "HLA-A66:05", "HLA-A66:06", "HLA-A66:07", "HLA-A66:08", "HLA-A66:09", "HLA-A66:10", "HLA-A66:11",
    "HLA-A66:12", "HLA-A66:13", "HLA-A66:14", "HLA-A66:15", "HLA-A68:01", "HLA-A68:02", "HLA-A68:03", "HLA-A68:04",
    "HLA-A68:05", "HLA-A68:06", "HLA-A68:07", "HLA-A68:08", "HLA-A68:09", "HLA-A68:10", "HLA-A68:12", "HLA-A68:13",
    "HLA-A68:14", "HLA-A68:15", "HLA-A68:16", "HLA-A68:17", "HLA-A68:19", "HLA-A68:20", "HLA-A68:21", "HLA-A68:22",
    "HLA-A68:23", "HLA-A68:24", "HLA-A68:25", "HLA-A68:26", "HLA-A68:27", "HLA-A68:28", "HLA-A68:29", "HLA-A68:30",
    "HLA-A68:31", "HLA-A68:32", "HLA-A68:33", "HLA-A68:34", "HLA-A68:35", "HLA-A68:36", "HLA-A68:37", "HLA-A68:38",
    "HLA-A68:39", "HLA-A68:40", "HLA-A68:41", "HLA-A68:42", "HLA-A68:43", "HLA-A68:44", "HLA-A68:45", "HLA-A68:46",
    "HLA-A68:47", "HLA-A68:48", "HLA-A68:50", "HLA-A68:51", "HLA-A68:52", "HLA-A68:53", "HLA-A68:54", "HLA-A69:01",
    "HLA-A74:01", "HLA-A74:02", "HLA-A74:03", "HLA-A74:04", "HLA-A74:05", "HLA-A74:06", "HLA-A74:07", "HLA-A74:08",
    "HLA-A74:09", "HLA-A74:10", "HLA-A74:11", "HLA-A74:13", "HLA-A80:01", "HLA-A80:02", "HLA-B07:02", "HLA-B07:03",
    "HLA-B07:04", "HLA-B07:05", "HLA-B07:06", "HLA-B07:07", "HLA-B07:08", "HLA-B07:09", "HLA-B07:10", "HLA-B07:11",
    "HLA-B07:12", "HLA-B07:13", "HLA-B07:14", "HLA-B07:15", "HLA-B07:16", "HLA-B07:17", "HLA-B07:18", "HLA-B07:19",
    "HLA-B07:20", "HLA-B07:21", "HLA-B07:22", "HLA-B07:23", "HLA-B07:24", "HLA-B07:25", "HLA-B07:26", "HLA-B07:27",
    "HLA-B07:28", "HLA-B07:29", "HLA-B07:30", "HLA-B07:31", "HLA-B07:32", "HLA-B07:33", "HLA-B07:34", "HLA-B07:35",
    "HLA-B07:36", "HLA-B07:37", "HLA-B07:38", "HLA-B07:39", "HLA-B07:40", "HLA-B07:41", "HLA-B07:42", "HLA-B07:43",
    "HLA-B07:44", "HLA-B07:45", "HLA-B07:46", "HLA-B07:47", "HLA-B07:48", "HLA-B07:50", "HLA-B07:51", "HLA-B07:52",
    "HLA-B07:53", "HLA-B07:54", "HLA-B07:55", "HLA-B07:56", "HLA-B07:57", "HLA-B07:58", "HLA-B07:59", "HLA-B07:60",
    "HLA-B07:61", "HLA-B07:62", "HLA-B07:63", "HLA-B07:64", "HLA-B07:65", "HLA-B07:66", "HLA-B07:68", "HLA-B07:69",
    "HLA-B07:70", "HLA-B07:71", "HLA-B07:72", "HLA-B07:73", "HLA-B07:74", "HLA-B07:75", "HLA-B07:76", "HLA-B07:77",
    "HLA-B07:78", "HLA-B07:79", "HLA-B07:80", "HLA-B07:81", "HLA-B07:82", "HLA-B07:83", "HLA-B07:84", "HLA-B07:85",
    "HLA-B07:86", "HLA-B07:87", "HLA-B07:88", "HLA-B07:89", "HLA-B07:90", "HLA-B07:91", "HLA-B07:92", "HLA-B07:93",
    "HLA-B07:94", "HLA-B07:95", "HLA-B07:96", "HLA-B07:97", "HLA-B07:98", "HLA-B07:99", "HLA-B07:100", "HLA-B07:101",
    "HLA-B07:102", "HLA-B07:103", "HLA-B07:104", "HLA-B07:105", "HLA-B07:106", "HLA-B07:107", "HLA-B07:108", "HLA-B07:109",
    "HLA-B07:110", "HLA-B07:112", "HLA-B07:113", "HLA-B07:114", "HLA-B07:115", "HLA-B08:01", "HLA-B08:02", "HLA-B08:03",
    "HLA-B08:04", "HLA-B08:05", "HLA-B08:07", "HLA-B08:09", "HLA-B08:10", "HLA-B08:11", "HLA-B08:12", "HLA-B08:13",
    "HLA-B08:14", "HLA-B08:15", "HLA-B08:16", "HLA-B08:17", "HLA-B08:18", "HLA-B08:20", "HLA-B08:21", "HLA-B08:22",
    "HLA-B08:23", "HLA-B08:24", "HLA-B08:25", "HLA-B08:26", "HLA-B08:27", "HLA-B08:28", "HLA-B08:29", "HLA-B08:31",
    "HLA-B08:32", "HLA-B08:33", "HLA-B08:34", "HLA-B08:35", "HLA-B08:36", "HLA-B08:37", "HLA-B08:38", "HLA-B08:39",
    "HLA-B08:40", "HLA-B08:41", "HLA-B08:42", "HLA-B08:43", "HLA-B08:44", "HLA-B08:45", "HLA-B08:46", "HLA-B08:47",
    "HLA-B08:48", "HLA-B08:49", "HLA-B08:50", "HLA-B08:51", "HLA-B08:52", "HLA-B08:53", "HLA-B08:54", "HLA-B08:55",
    "HLA-B08:56", "HLA-B08:57", "HLA-B08:58", "HLA-B08:59", "HLA-B08:60", "HLA-B08:61", "HLA-B08:62", "HLA-B13:01",
    "HLA-B13:02", "HLA-B13:03", "HLA-B13:04", "HLA-B13:06", "HLA-B13:09", "HLA-B13:10", "HLA-B13:11", "HLA-B13:12",
    "HLA-B13:13", "HLA-B13:14", "HLA-B13:15", "HLA-B13:16", "HLA-B13:17", "HLA-B13:18", "HLA-B13:19", "HLA-B13:20",
    "HLA-B13:21", "HLA-B13:22", "HLA-B13:23", "HLA-B13:25", "HLA-B13:26", "HLA-B13:27", "HLA-B13:28", "HLA-B13:29",
    "HLA-B13:30", "HLA-B13:31", "HLA-B13:32", "HLA-B13:33", "HLA-B13:34", "HLA-B13:35", "HLA-B13:36", "HLA-B13:37",
    "HLA-B13:38", "HLA-B13:39", "HLA-B14:01", "HLA-B14:02", "HLA-B14:03", "HLA-B14:04", "HLA-B14:05", "HLA-B14:06",
    "HLA-B14:08", "HLA-B14:09", "HLA-B14:10", "HLA-B14:11", "HLA-B14:12", "HLA-B14:13", "HLA-B14:14", "HLA-B14:15",
    "HLA-B14:16", "HLA-B14:17", "HLA-B14:18", "HLA-B15:01", "HLA-B15:02", "HLA-B15:03", "HLA-B15:04", "HLA-B15:05",
    "HLA-B15:06", "HLA-B15:07", "HLA-B15:08", "HLA-B15:09", "HLA-B15:10", "HLA-B15:11", "HLA-B15:12", "HLA-B15:13",
    "HLA-B15:14", "HLA-B15:15", "HLA-B15:16", "HLA-B15:17", "HLA-B15:18", "HLA-B15:19", "HLA-B15:20", "HLA-B15:21",
    "HLA-B15:23", "HLA-B15:24", "HLA-B15:25", "HLA-B15:27", "HLA-B15:28", "HLA-B15:29", "HLA-B15:30", "HLA-B15:31",
    "HLA-B15:32", "HLA-B15:33", "HLA-B15:34", "HLA-B15:35", "HLA-B15:36", "HLA-B15:37", "HLA-B15:38", "HLA-B15:39",
    "HLA-B15:40", "HLA-B15:42", "HLA-B15:43", "HLA-B15:44", "HLA-B15:45", "HLA-B15:46", "HLA-B15:47", "HLA-B15:48",
    "HLA-B15:49", "HLA-B15:50", "HLA-B15:51", "HLA-B15:52", "HLA-B15:53", "HLA-B15:54", "HLA-B15:55", "HLA-B15:56",
    "HLA-B15:57", "HLA-B15:58", "HLA-B15:60", "HLA-B15:61", "HLA-B15:62", "HLA-B15:63", "HLA-B15:64", "HLA-B15:65",
    "HLA-B15:66", "HLA-B15:67", "HLA-B15:68", "HLA-B15:69", "HLA-B15:70", "HLA-B15:71", "HLA-B15:72", "HLA-B15:73",
    "HLA-B15:74", "HLA-B15:75", "HLA-B15:76", "HLA-B15:77", "HLA-B15:78", "HLA-B15:80", "HLA-B15:81", "HLA-B15:82",
    "HLA-B15:83", "HLA-B15:84", "HLA-B15:85", "HLA-B15:86", "HLA-B15:87", "HLA-B15:88", "HLA-B15:89", "HLA-B15:90",
    "HLA-B15:91", "HLA-B15:92", "HLA-B15:93", "HLA-B15:95", "HLA-B15:96", "HLA-B15:97", "HLA-B15:98", "HLA-B15:99",
    "HLA-B15:101", "HLA-B15:102", "HLA-B15:103", "HLA-B15:104", "HLA-B15:105", "HLA-B15:106", "HLA-B15:107", "HLA-B15:108",
    "HLA-B15:109", "HLA-B15:110", "HLA-B15:112", "HLA-B15:113", "HLA-B15:114", "HLA-B15:115", "HLA-B15:116", "HLA-B15:117",
    "HLA-B15:118", "HLA-B15:119", "HLA-B15:120", "HLA-B15:121", "HLA-B15:122", "HLA-B15:123", "HLA-B15:124", "HLA-B15:125",
    "HLA-B15:126", "HLA-B15:127", "HLA-B15:128", "HLA-B15:129", "HLA-B15:131", "HLA-B15:132", "HLA-B15:133", "HLA-B15:134",
    "HLA-B15:135", "HLA-B15:136", "HLA-B15:137", "HLA-B15:138", "HLA-B15:139", "HLA-B15:140", "HLA-B15:141", "HLA-B15:142",
    "HLA-B15:143", "HLA-B15:144", "HLA-B15:145", "HLA-B15:146", "HLA-B15:147", "HLA-B15:148", "HLA-B15:150", "HLA-B15:151",
    "HLA-B15:152", "HLA-B15:153", "HLA-B15:154", "HLA-B15:155", "HLA-B15:156", "HLA-B15:157", "HLA-B15:158", "HLA-B15:159",
    "HLA-B15:160", "HLA-B15:161", "HLA-B15:162", "HLA-B15:163", "HLA-B15:164", "HLA-B15:165", "HLA-B15:166", "HLA-B15:167",
    "HLA-B15:168", "HLA-B15:169", "HLA-B15:170", "HLA-B15:171", "HLA-B15:172", "HLA-B15:173", "HLA-B15:174", "HLA-B15:175",
    "HLA-B15:176", "HLA-B15:177", "HLA-B15:178", "HLA-B15:179", "HLA-B15:180", "HLA-B15:183", "HLA-B15:184", "HLA-B15:185",
    "HLA-B15:186", "HLA-B15:187", "HLA-B15:188", "HLA-B15:189", "HLA-B15:191", "HLA-B15:192", "HLA-B15:193", "HLA-B15:194",
    "HLA-B15:195", "HLA-B15:196", "HLA-B15:197", "HLA-B15:198", "HLA-B15:199", "HLA-B15:200", "HLA-B15:201", "HLA-B15:202",
    "HLA-B18:01", "HLA-B18:02", "HLA-B18:03", "HLA-B18:04", "HLA-B18:05", "HLA-B18:06", "HLA-B18:07", "HLA-B18:08",
    "HLA-B18:09", "HLA-B18:10", "HLA-B18:11", "HLA-B18:12", "HLA-B18:13", "HLA-B18:14", "HLA-B18:15", "HLA-B18:18",
    "HLA-B18:19", "HLA-B18:20", "HLA-B18:21", "HLA-B18:22", "HLA-B18:24", "HLA-B18:25", "HLA-B18:26", "HLA-B18:27",
    "HLA-B18:28", "HLA-B18:29", "HLA-B18:30", "HLA-B18:31", "HLA-B18:32", "HLA-B18:33", "HLA-B18:34", "HLA-B18:35",
    "HLA-B18:36", "HLA-B18:37", "HLA-B18:38", "HLA-B18:39", "HLA-B18:40", "HLA-B18:41", "HLA-B18:42", "HLA-B18:43",
    "HLA-B18:44", "HLA-B18:45", "HLA-B18:46", "HLA-B18:47", "HLA-B18:48", "HLA-B18:49", "HLA-B18:50", "HLA-B27:01",
    "HLA-B27:02", "HLA-B27:03", "HLA-B27:04", "HLA-B27:05", "HLA-B27:06", "HLA-B27:07", "HLA-B27:08", "HLA-B27:09",
    "HLA-B27:10", "HLA-B27:11", "HLA-B27:12", "HLA-B27:13", "HLA-B27:14", "HLA-B27:15", "HLA-B27:16", "HLA-B27:17",
    "HLA-B27:18", "HLA-B27:19", "HLA-B27:20", "HLA-B27:21", "HLA-B27:23", "HLA-B27:24", "HLA-B27:25", "HLA-B27:26",
    "HLA-B27:27", "HLA-B27:28", "HLA-B27:29", "HLA-B27:30", "HLA-B27:31", "HLA-B27:32", "HLA-B27:33", "HLA-B27:34",
    "HLA-B27:35", "HLA-B27:36", "HLA-B27:37", "HLA-B27:38", "HLA-B27:39", "HLA-B27:40", "HLA-B27:41", "HLA-B27:42",
    "HLA-B27:43", "HLA-B27:44", "HLA-B27:45", "HLA-B27:46", "HLA-B27:47", "HLA-B27:48", "HLA-B27:49", "HLA-B27:50",
    "HLA-B27:51", "HLA-B27:52", "HLA-B27:53", "HLA-B27:54", "HLA-B27:55", "HLA-B27:56", "HLA-B27:57", "HLA-B27:58",
    "HLA-B27:60", "HLA-B27:61", "HLA-B27:62", "HLA-B27:63", "HLA-B27:67", "HLA-B27:68", "HLA-B27:69", "HLA-B35:01",
    "HLA-B35:02", "HLA-B35:03", "HLA-B35:04", "HLA-B35:05", "HLA-B35:06", "HLA-B35:07", "HLA-B35:08", "HLA-B35:09",
    "HLA-B35:10", "HLA-B35:11", "HLA-B35:12", "HLA-B35:13", "HLA-B35:14", "HLA-B35:15", "HLA-B35:16", "HLA-B35:17",
    "HLA-B35:18", "HLA-B35:19", "HLA-B35:20", "HLA-B35:21", "HLA-B35:22", "HLA-B35:23", "HLA-B35:24", "HLA-B35:25",
    "HLA-B35:26", "HLA-B35:27", "HLA-B35:28", "HLA-B35:29", "HLA-B35:30", "HLA-B35:31", "HLA-B35:32", "HLA-B35:33",
    "HLA-B35:34", "HLA-B35:35", "HLA-B35:36", "HLA-B35:37", "HLA-B35:38", "HLA-B35:39", "HLA-B35:41", "HLA-B35:42",
    "HLA-B35:43", "HLA-B35:44", "HLA-B35:45", "HLA-B35:46", "HLA-B35:47", "HLA-B35:48", "HLA-B35:49", "HLA-B35:50",
    "HLA-B35:51", "HLA-B35:52", "HLA-B35:54", "HLA-B35:55", "HLA-B35:56", "HLA-B35:57", "HLA-B35:58", "HLA-B35:59",
    "HLA-B35:60", "HLA-B35:61", "HLA-B35:62", "HLA-B35:63", "HLA-B35:64", "HLA-B35:66", "HLA-B35:67", "HLA-B35:68",
    "HLA-B35:69", "HLA-B35:70", "HLA-B35:71", "HLA-B35:72", "HLA-B35:74", "HLA-B35:75", "HLA-B35:76", "HLA-B35:77",
    "HLA-B35:78", "HLA-B35:79", "HLA-B35:80", "HLA-B35:81", "HLA-B35:82", "HLA-B35:83", "HLA-B35:84", "HLA-B35:85",
    "HLA-B35:86", "HLA-B35:87", "HLA-B35:88", "HLA-B35:89", "HLA-B35:90", "HLA-B35:91", "HLA-B35:92", "HLA-B35:93",
    "HLA-B35:94", "HLA-B35:95", "HLA-B35:96", "HLA-B35:97", "HLA-B35:98", "HLA-B35:99", "HLA-B35:100", "HLA-B35:101",
    "HLA-B35:102", "HLA-B35:103", "HLA-B35:104", "HLA-B35:105", "HLA-B35:106", "HLA-B35:107", "HLA-B35:108", "HLA-B35:109",
    "HLA-B35:110", "HLA-B35:111", "HLA-B35:112", "HLA-B35:113", "HLA-B35:114", "HLA-B35:115", "HLA-B35:116", "HLA-B35:117",
    "HLA-B35:118", "HLA-B35:119", "HLA-B35:120", "HLA-B35:121", "HLA-B35:122", "HLA-B35:123", "HLA-B35:124", "HLA-B35:125",
    "HLA-B35:126", "HLA-B35:127", "HLA-B35:128", "HLA-B35:131", "HLA-B35:132", "HLA-B35:133", "HLA-B35:135", "HLA-B35:136",
    "HLA-B35:137", "HLA-B35:138", "HLA-B35:139", "HLA-B35:140", "HLA-B35:141", "HLA-B35:142", "HLA-B35:143", "HLA-B35:144",
    "HLA-B37:01", "HLA-B37:02", "HLA-B37:04", "HLA-B37:05", "HLA-B37:06", "HLA-B37:07", "HLA-B37:08", "HLA-B37:09",
    "HLA-B37:10", "HLA-B37:11", "HLA-B37:12", "HLA-B37:13", "HLA-B37:14", "HLA-B37:15", "HLA-B37:17", "HLA-B37:18",
    "HLA-B37:19", "HLA-B37:20", "HLA-B37:21", "HLA-B37:22", "HLA-B37:23", "HLA-B38:01", "HLA-B38:02", "HLA-B38:03",
    "HLA-B38:04", "HLA-B38:05", "HLA-B38:06", "HLA-B38:07", "HLA-B38:08", "HLA-B38:09", "HLA-B38:10", "HLA-B38:11",
    "HLA-B38:12", "HLA-B38:13", "HLA-B38:14", "HLA-B38:15", "HLA-B38:16", "HLA-B38:17", "HLA-B38:18", "HLA-B38:19",
    "HLA-B38:20", "HLA-B38:21", "HLA-B38:22", "HLA-B38:23", "HLA-B39:01", "HLA-B39:02", "HLA-B39:03", "HLA-B39:04",
    "HLA-B39:05", "HLA-B39:06", "HLA-B39:07", "HLA-B39:08", "HLA-B39:09", "HLA-B39:10", "HLA-B39:11", "HLA-B39:12",
    "HLA-B39:13", "HLA-B39:14", "HLA-B39:15", "HLA-B39:16", "HLA-B39:17", "HLA-B39:18", "HLA-B39:19", "HLA-B39:20",
    "HLA-B39:22", "HLA-B39:23", "HLA-B39:24", "HLA-B39:26", "HLA-B39:27", "HLA-B39:28", "HLA-B39:29", "HLA-B39:30",
    "HLA-B39:31", "HLA-B39:32", "HLA-B39:33", "HLA-B39:34", "HLA-B39:35", "HLA-B39:36", "HLA-B39:37", "HLA-B39:39",
    "HLA-B39:41", "HLA-B39:42", "HLA-B39:43", "HLA-B39:44", "HLA-B39:45", "HLA-B39:46", "HLA-B39:47", "HLA-B39:48",
    "HLA-B39:49", "HLA-B39:50", "HLA-B39:51", "HLA-B39:52", "HLA-B39:53", "HLA-B39:54", "HLA-B39:55", "HLA-B39:56",
    "HLA-B39:57", "HLA-B39:58", "HLA-B39:59", "HLA-B39:60", "HLA-B40:01", "HLA-B40:02", "HLA-B40:03", "HLA-B40:04",
    "HLA-B40:05", "HLA-B40:06", "HLA-B40:07", "HLA-B40:08", "HLA-B40:09", "HLA-B40:10", "HLA-B40:11", "HLA-B40:12",
    "HLA-B40:13", "HLA-B40:14", "HLA-B40:15", "HLA-B40:16", "HLA-B40:18", "HLA-B40:19", "HLA-B40:20", "HLA-B40:21",
    "HLA-B40:23", "HLA-B40:24", "HLA-B40:25", "HLA-B40:26", "HLA-B40:27", "HLA-B40:28", "HLA-B40:29", "HLA-B40:30",
    "HLA-B40:31", "HLA-B40:32", "HLA-B40:33", "HLA-B40:34", "HLA-B40:35", "HLA-B40:36", "HLA-B40:37", "HLA-B40:38",
    "HLA-B40:39", "HLA-B40:40", "HLA-B40:42", "HLA-B40:43", "HLA-B40:44", "HLA-B40:45", "HLA-B40:46", "HLA-B40:47",
    "HLA-B40:48", "HLA-B40:49", "HLA-B40:50", "HLA-B40:51", "HLA-B40:52", "HLA-B40:53", "HLA-B40:54", "HLA-B40:55",
    "HLA-B40:56", "HLA-B40:57", "HLA-B40:58", "HLA-B40:59", "HLA-B40:60", "HLA-B40:61", "HLA-B40:62", "HLA-B40:63",
    "HLA-B40:64", "HLA-B40:65", "HLA-B40:66", "HLA-B40:67", "HLA-B40:68", "HLA-B40:69", "HLA-B40:70", "HLA-B40:71",
    "HLA-B40:72", "HLA-B40:73", "HLA-B40:74", "HLA-B40:75", "HLA-B40:76", "HLA-B40:77", "HLA-B40:78", "HLA-B40:79",
    "HLA-B40:80", "HLA-B40:81", "HLA-B40:82", "HLA-B40:83", "HLA-B40:84", "HLA-B40:85", "HLA-B40:86", "HLA-B40:87",
    "HLA-B40:88", "HLA-B40:89", "HLA-B40:90", "HLA-B40:91", "HLA-B40:92", "HLA-B40:93", "HLA-B40:94", "HLA-B40:95",
    "HLA-B40:96", "HLA-B40:97", "HLA-B40:98", "HLA-B40:99", "HLA-B40:100", "HLA-B40:101", "HLA-B40:102", "HLA-B40:103",
    "HLA-B40:104", "HLA-B40:105", "HLA-B40:106", "HLA-B40:107", "HLA-B40:108", "HLA-B40:109", "HLA-B40:110", "HLA-B40:111",
    "HLA-B40:112", "HLA-B40:113", "HLA-B40:114", "HLA-B40:115", "HLA-B40:116", "HLA-B40:117", "HLA-B40:119", "HLA-B40:120",
    "HLA-B40:121", "HLA-B40:122", "HLA-B40:123", "HLA-B40:124", "HLA-B40:125", "HLA-B40:126", "HLA-B40:127", "HLA-B40:128",
    "HLA-B40:129", "HLA-B40:130", "HLA-B40:131", "HLA-B40:132", "HLA-B40:134", "HLA-B40:135", "HLA-B40:136", "HLA-B40:137",
    "HLA-B40:138", "HLA-B40:139", "HLA-B40:140", "HLA-B40:141", "HLA-B40:143", "HLA-B40:145", "HLA-B40:146", "HLA-B40:147",
    "HLA-B41:01", "HLA-B41:02", "HLA-B41:03", "HLA-B41:04", "HLA-B41:05", "HLA-B41:06", "HLA-B41:07", "HLA-B41:08",
    "HLA-B41:09", "HLA-B41:10", "HLA-B41:11", "HLA-B41:12", "HLA-B42:01", "HLA-B42:02", "HLA-B42:04", "HLA-B42:05",
    "HLA-B42:06", "HLA-B42:07", "HLA-B42:08", "HLA-B42:09", "HLA-B42:10", "HLA-B42:11", "HLA-B42:12", "HLA-B42:13",
    "HLA-B42:14", "HLA-B44:02", "HLA-B44:03", "HLA-B44:04", "HLA-B44:05", "HLA-B44:06", "HLA-B44:07", "HLA-B44:08",
    "HLA-B44:09", "HLA-B44:10", "HLA-B44:11", "HLA-B44:12", "HLA-B44:13", "HLA-B44:14", "HLA-B44:15", "HLA-B44:16",
    "HLA-B44:17", "HLA-B44:18", "HLA-B44:20", "HLA-B44:21", "HLA-B44:22", "HLA-B44:24", "HLA-B44:25", "HLA-B44:26",
    "HLA-B44:27", "HLA-B44:28", "HLA-B44:29", "HLA-B44:30", "HLA-B44:31", "HLA-B44:32", "HLA-B44:33", "HLA-B44:34",
    "HLA-B44:35", "HLA-B44:36", "HLA-B44:37", "HLA-B44:38", "HLA-B44:39", "HLA-B44:40", "HLA-B44:41", "HLA-B44:42",
    "HLA-B44:43", "HLA-B44:44", "HLA-B44:45", "HLA-B44:46", "HLA-B44:47", "HLA-B44:48", "HLA-B44:49", "HLA-B44:50",
    "HLA-B44:51", "HLA-B44:53", "HLA-B44:54", "HLA-B44:55", "HLA-B44:57", "HLA-B44:59", "HLA-B44:60", "HLA-B44:62",
    "HLA-B44:63", "HLA-B44:64", "HLA-B44:65", "HLA-B44:66", "HLA-B44:67", "HLA-B44:68", "HLA-B44:69", "HLA-B44:70",
    "HLA-B44:71", "HLA-B44:72", "HLA-B44:73", "HLA-B44:74", "HLA-B44:75", "HLA-B44:76", "HLA-B44:77", "HLA-B44:78",
    "HLA-B44:79", "HLA-B44:80", "HLA-B44:81", "HLA-B44:82", "HLA-B44:83", "HLA-B44:84", "HLA-B44:85", "HLA-B44:86",
    "HLA-B44:87", "HLA-B44:88", "HLA-B44:89", "HLA-B44:90", "HLA-B44:91", "HLA-B44:92", "HLA-B44:93", "HLA-B44:94",
    "HLA-B44:95", "HLA-B44:96", "HLA-B44:97", "HLA-B44:98", "HLA-B44:99", "HLA-B44:100", "HLA-B44:101", "HLA-B44:102",
    "HLA-B44:103", "HLA-B44:104", "HLA-B44:105", "HLA-B44:106", "HLA-B44:107", "HLA-B44:109", "HLA-B44:110", "HLA-B45:01",
    "HLA-B45:02", "HLA-B45:03", "HLA-B45:04", "HLA-B45:05", "HLA-B45:06", "HLA-B45:07", "HLA-B45:08", "HLA-B45:09",
    "HLA-B45:10", "HLA-B45:11", "HLA-B45:12", "HLA-B46:01", "HLA-B46:02", "HLA-B46:03", "HLA-B46:04", "HLA-B46:05",
    "HLA-B46:06", "HLA-B46:08", "HLA-B46:09", "HLA-B46:10", "HLA-B46:11", "HLA-B46:12", "HLA-B46:13", "HLA-B46:14",
    "HLA-B46:16", "HLA-B46:17", "HLA-B46:18", "HLA-B46:19", "HLA-B46:20", "HLA-B46:21", "HLA-B46:22", "HLA-B46:23",
    "HLA-B46:24", "HLA-B47:01", "HLA-B47:02", "HLA-B47:03", "HLA-B47:04", "HLA-B47:05", "HLA-B47:06", "HLA-B47:07",
    "HLA-B48:01", "HLA-B48:02", "HLA-B48:03", "HLA-B48:04", "HLA-B48:05", "HLA-B48:06", "HLA-B48:07", "HLA-B48:08",
    "HLA-B48:09", "HLA-B48:10", "HLA-B48:11", "HLA-B48:12", "HLA-B48:13", "HLA-B48:14", "HLA-B48:15", "HLA-B48:16",
    "HLA-B48:17", "HLA-B48:18", "HLA-B48:19", "HLA-B48:20", "HLA-B48:21", "HLA-B48:22", "HLA-B48:23", "HLA-B49:01",
    "HLA-B49:02", "HLA-B49:03", "HLA-B49:04", "HLA-B49:05", "HLA-B49:06", "HLA-B49:07", "HLA-B49:08", "HLA-B49:09",
    "HLA-B49:10", "HLA-B50:01", "HLA-B50:02", "HLA-B50:04", "HLA-B50:05", "HLA-B50:06", "HLA-B50:07", "HLA-B50:08",
    "HLA-B50:09", "HLA-B51:01", "HLA-B51:02", "HLA-B51:03", "HLA-B51:04", "HLA-B51:05", "HLA-B51:06", "HLA-B51:07",
    "HLA-B51:08", "HLA-B51:09", "HLA-B51:12", "HLA-B51:13", "HLA-B51:14", "HLA-B51:15", "HLA-B51:16", "HLA-B51:17",
    "HLA-B51:18", "HLA-B51:19", "HLA-B51:20", "HLA-B51:21", "HLA-B51:22", "HLA-B51:23", "HLA-B51:24", "HLA-B51:26",
    "HLA-B51:28", "HLA-B51:29", "HLA-B51:30", "HLA-B51:31", "HLA-B51:32", "HLA-B51:33", "HLA-B51:34", "HLA-B51:35",
    "HLA-B51:36", "HLA-B51:37", "HLA-B51:38", "HLA-B51:39", "HLA-B51:40", "HLA-B51:42", "HLA-B51:43", "HLA-B51:45",
    "HLA-B51:46", "HLA-B51:48", "HLA-B51:49", "HLA-B51:50", "HLA-B51:51", "HLA-B51:52", "HLA-B51:53", "HLA-B51:54",
    "HLA-B51:55", "HLA-B51:56", "HLA-B51:57", "HLA-B51:58", "HLA-B51:59", "HLA-B51:60", "HLA-B51:61", "HLA-B51:62",
    "HLA-B51:63", "HLA-B51:64", "HLA-B51:65", "HLA-B51:66", "HLA-B51:67", "HLA-B51:68", "HLA-B51:69", "HLA-B51:70",
    "HLA-B51:71", "HLA-B51:72", "HLA-B51:73", "HLA-B51:74", "HLA-B51:75", "HLA-B51:76", "HLA-B51:77", "HLA-B51:78",
    "HLA-B51:79", "HLA-B51:80", "HLA-B51:81", "HLA-B51:82", "HLA-B51:83", "HLA-B51:84", "HLA-B51:85", "HLA-B51:86",
    "HLA-B51:87", "HLA-B51:88", "HLA-B51:89", "HLA-B51:90", "HLA-B51:91", "HLA-B51:92", "HLA-B51:93", "HLA-B51:94",
    "HLA-B51:95", "HLA-B51:96", "HLA-B52:01", "HLA-B52:02", "HLA-B52:03", "HLA-B52:04", "HLA-B52:05", "HLA-B52:06",
    "HLA-B52:07", "HLA-B52:08", "HLA-B52:09", "HLA-B52:10", "HLA-B52:11", "HLA-B52:12", "HLA-B52:13", "HLA-B52:14",
    "HLA-B52:15", "HLA-B52:16", "HLA-B52:17", "HLA-B52:18", "HLA-B52:19", "HLA-B52:20", "HLA-B52:21", "HLA-B53:01",
    "HLA-B53:02", "HLA-B53:03", "HLA-B53:04", "HLA-B53:05", "HLA-B53:06", "HLA-B53:07", "HLA-B53:08", "HLA-B53:09",
    "HLA-B53:10", "HLA-B53:11", "HLA-B53:12", "HLA-B53:13", "HLA-B53:14", "HLA-B53:15", "HLA-B53:16", "HLA-B53:17",
    "HLA-B53:18", "HLA-B53:19", "HLA-B53:20", "HLA-B53:21", "HLA-B53:22", "HLA-B53:23", "HLA-B54:01", "HLA-B54:02",
    "HLA-B54:03", "HLA-B54:04", "HLA-B54:06", "HLA-B54:07", "HLA-B54:09", "HLA-B54:10", "HLA-B54:11", "HLA-B54:12",
    "HLA-B54:13", "HLA-B54:14", "HLA-B54:15", "HLA-B54:16", "HLA-B54:17", "HLA-B54:18", "HLA-B54:19", "HLA-B54:20",
    "HLA-B54:21", "HLA-B54:22", "HLA-B54:23", "HLA-B55:01", "HLA-B55:02", "HLA-B55:03", "HLA-B55:04", "HLA-B55:05",
    "HLA-B55:07", "HLA-B55:08", "HLA-B55:09", "HLA-B55:10", "HLA-B55:11", "HLA-B55:12", "HLA-B55:13", "HLA-B55:14",
    "HLA-B55:15", "HLA-B55:16", "HLA-B55:17", "HLA-B55:18", "HLA-B55:19", "HLA-B55:20", "HLA-B55:21", "HLA-B55:22",
    "HLA-B55:23", "HLA-B55:24", "HLA-B55:25", "HLA-B55:26", "HLA-B55:27", "HLA-B55:28", "HLA-B55:29", "HLA-B55:30",
    "HLA-B55:31", "HLA-B55:32", "HLA-B55:33", "HLA-B55:34", "HLA-B55:35", "HLA-B55:36", "HLA-B55:37", "HLA-B55:38",
    "HLA-B55:39", "HLA-B55:40", "HLA-B55:41", "HLA-B55:42", "HLA-B55:43", "HLA-B56:01", "HLA-B56:02", "HLA-B56:03",
    "HLA-B56:04", "HLA-B56:05", "HLA-B56:06", "HLA-B56:07", "HLA-B56:08", "HLA-B56:09", "HLA-B56:10", "HLA-B56:11",
    "HLA-B56:12", "HLA-B56:13", "HLA-B56:14", "HLA-B56:15", "HLA-B56:16", "HLA-B56:17", "HLA-B56:18", "HLA-B56:20",
    "HLA-B56:21", "HLA-B56:22", "HLA-B56:23", "HLA-B56:24", "HLA-B56:25", "HLA-B56:26", "HLA-B56:27", "HLA-B56:29",
    "HLA-B57:01", "HLA-B57:02", "HLA-B57:03", "HLA-B57:04", "HLA-B57:05", "HLA-B57:06", "HLA-B57:07", "HLA-B57:08",
    "HLA-B57:09", "HLA-B57:10", "HLA-B57:11", "HLA-B57:12", "HLA-B57:13", "HLA-B57:14", "HLA-B57:15", "HLA-B57:16",
    "HLA-B57:17", "HLA-B57:18", "HLA-B57:19", "HLA-B57:20", "HLA-B57:21", "HLA-B57:22", "HLA-B57:23", "HLA-B57:24",
    "HLA-B57:25", "HLA-B57:26", "HLA-B57:27", "HLA-B57:29", "HLA-B57:30", "HLA-B57:31", "HLA-B57:32", "HLA-B58:01",
    "HLA-B58:02", "HLA-B58:04", "HLA-B58:05", "HLA-B58:06", "HLA-B58:07", "HLA-B58:08", "HLA-B58:09", "HLA-B58:11",
    "HLA-B58:12", "HLA-B58:13", "HLA-B58:14", "HLA-B58:15", "HLA-B58:16", "HLA-B58:18", "HLA-B58:19", "HLA-B58:20",
    "HLA-B58:21", "HLA-B58:22", "HLA-B58:23", "HLA-B58:24", "HLA-B58:25", "HLA-B58:26", "HLA-B58:27", "HLA-B58:28",
    "HLA-B58:29", "HLA-B58:30", "HLA-B59:01", "HLA-B59:02", "HLA-B59:03", "HLA-B59:04", "HLA-B59:05", "HLA-B67:01",
    "HLA-B67:02", "HLA-B73:01", "HLA-B73:02", "HLA-B78:01", "HLA-B78:02", "HLA-B78:03", "HLA-B78:04", "HLA-B78:05",
    "HLA-B78:06", "HLA-B78:07", "HLA-B81:01", "HLA-B81:02", "HLA-B81:03", "HLA-B81:05", "HLA-B82:01", "HLA-B82:02",
    "HLA-B82:03", "HLA-B83:01", "HLA-C01:02", "HLA-C01:03", "HLA-C01:04", "HLA-C01:05", "HLA-C01:06", "HLA-C01:07",
    "HLA-C01:08", "HLA-C01:09", "HLA-C01:10", "HLA-C01:11", "HLA-C01:12", "HLA-C01:13", "HLA-C01:14", "HLA-C01:15",
    "HLA-C01:16", "HLA-C01:17", "HLA-C01:18", "HLA-C01:19", "HLA-C01:20", "HLA-C01:21", "HLA-C01:22", "HLA-C01:23",
    "HLA-C01:24", "HLA-C01:25", "HLA-C01:26", "HLA-C01:27", "HLA-C01:28", "HLA-C01:29", "HLA-C01:30", "HLA-C01:31",
    "HLA-C01:32", "HLA-C01:33", "HLA-C01:34", "HLA-C01:35", "HLA-C01:36", "HLA-C01:38", "HLA-C01:39", "HLA-C01:40",
    "HLA-C02:02", "HLA-C02:03", "HLA-C02:04", "HLA-C02:05", "HLA-C02:06", "HLA-C02:07", "HLA-C02:08", "HLA-C02:09",
    "HLA-C02:10", "HLA-C02:11", "HLA-C02:12", "HLA-C02:13", "HLA-C02:14", "HLA-C02:15", "HLA-C02:16", "HLA-C02:17",
    "HLA-C02:18", "HLA-C02:19", "HLA-C02:20", "HLA-C02:21", "HLA-C02:22", "HLA-C02:23", "HLA-C02:24", "HLA-C02:26",
    "HLA-C02:27", "HLA-C02:28", "HLA-C02:29", "HLA-C02:30", "HLA-C02:31", "HLA-C02:32", "HLA-C02:33", "HLA-C02:34",
    "HLA-C02:35", "HLA-C02:36", "HLA-C02:37", "HLA-C02:39", "HLA-C02:40", "HLA-C03:01", "HLA-C03:02", "HLA-C03:03",
    "HLA-C03:04", "HLA-C03:05", "HLA-C03:06", "HLA-C03:07", "HLA-C03:08", "HLA-C03:09", "HLA-C03:10", "HLA-C03:11",
    "HLA-C03:12", "HLA-C03:13", "HLA-C03:14", "HLA-C03:15", "HLA-C03:16", "HLA-C03:17", "HLA-C03:18", "HLA-C03:19",
    "HLA-C03:21", "HLA-C03:23", "HLA-C03:24", "HLA-C03:25", "HLA-C03:26", "HLA-C03:27", "HLA-C03:28", "HLA-C03:29",
    "HLA-C03:30", "HLA-C03:31", "HLA-C03:32", "HLA-C03:33", "HLA-C03:34", "HLA-C03:35", "HLA-C03:36", "HLA-C03:37",
    "HLA-C03:38", "HLA-C03:39", "HLA-C03:40", "HLA-C03:41", "HLA-C03:42", "HLA-C03:43", "HLA-C03:44", "HLA-C03:45",
    "HLA-C03:46", "HLA-C03:47", "HLA-C03:48", "HLA-C03:49", "HLA-C03:50", "HLA-C03:51", "HLA-C03:52", "HLA-C03:53",
    "HLA-C03:54", "HLA-C03:55", "HLA-C03:56", "HLA-C03:57", "HLA-C03:58", "HLA-C03:59", "HLA-C03:60", "HLA-C03:61",
    "HLA-C03:62", "HLA-C03:63", "HLA-C03:64", "HLA-C03:65", "HLA-C03:66", "HLA-C03:67", "HLA-C03:68", "HLA-C03:69",
    "HLA-C03:70", "HLA-C03:71", "HLA-C03:72", "HLA-C03:73", "HLA-C03:74", "HLA-C03:75", "HLA-C03:76", "HLA-C03:77",
    "HLA-C03:78", "HLA-C03:79", "HLA-C03:80", "HLA-C03:81", "HLA-C03:82", "HLA-C03:83", "HLA-C03:84", "HLA-C03:85",
    "HLA-C03:86", "HLA-C03:87", "HLA-C03:88", "HLA-C03:89", "HLA-C03:90", "HLA-C03:91", "HLA-C03:92", "HLA-C03:93",
    "HLA-C03:94", "HLA-C04:01", "HLA-C04:03", "HLA-C04:04", "HLA-C04:05", "HLA-C04:06", "HLA-C04:07", "HLA-C04:08",
    "HLA-C04:10", "HLA-C04:11", "HLA-C04:12", "HLA-C04:13", "HLA-C04:14", "HLA-C04:15", "HLA-C04:16", "HLA-C04:17",
    "HLA-C04:18", "HLA-C04:19", "HLA-C04:20", "HLA-C04:23", "HLA-C04:24", "HLA-C04:25", "HLA-C04:26", "HLA-C04:27",
    "HLA-C04:28", "HLA-C04:29", "HLA-C04:30", "HLA-C04:31", "HLA-C04:32", "HLA-C04:33", "HLA-C04:34", "HLA-C04:35",
    "HLA-C04:36", "HLA-C04:37", "HLA-C04:38", "HLA-C04:39", "HLA-C04:40", "HLA-C04:41", "HLA-C04:42", "HLA-C04:43",
    "HLA-C04:44", "HLA-C04:45", "HLA-C04:46", "HLA-C04:47", "HLA-C04:48", "HLA-C04:49", "HLA-C04:50", "HLA-C04:51",
    "HLA-C04:52", "HLA-C04:53", "HLA-C04:54", "HLA-C04:55", "HLA-C04:56", "HLA-C04:57", "HLA-C04:58", "HLA-C04:60",
    "HLA-C04:61", "HLA-C04:62", "HLA-C04:63", "HLA-C04:64", "HLA-C04:65", "HLA-C04:66", "HLA-C04:67", "HLA-C04:68",
    "HLA-C04:69", "HLA-C04:70", "HLA-C05:01", "HLA-C05:03", "HLA-C05:04", "HLA-C05:05", "HLA-C05:06", "HLA-C05:08",
    "HLA-C05:09", "HLA-C05:10", "HLA-C05:11", "HLA-C05:12", "HLA-C05:13", "HLA-C05:14", "HLA-C05:15", "HLA-C05:16",
    "HLA-C05:17", "HLA-C05:18", "HLA-C05:19", "HLA-C05:20", "HLA-C05:21", "HLA-C05:22", "HLA-C05:23", "HLA-C05:24",
    "HLA-C05:25", "HLA-C05:26", "HLA-C05:27", "HLA-C05:28", "HLA-C05:29", "HLA-C05:30", "HLA-C05:31", "HLA-C05:32",
    "HLA-C05:33", "HLA-C05:34", "HLA-C05:35", "HLA-C05:36", "HLA-C05:37", "HLA-C05:38", "HLA-C05:39", "HLA-C05:40",
    "HLA-C05:41", "HLA-C05:42", "HLA-C05:43", "HLA-C05:44", "HLA-C05:45", "HLA-C06:02", "HLA-C06:03", "HLA-C06:04",
    "HLA-C06:05", "HLA-C06:06", "HLA-C06:07", "HLA-C06:08", "HLA-C06:09", "HLA-C06:10", "HLA-C06:11", "HLA-C06:12",
    "HLA-C06:13", "HLA-C06:14", "HLA-C06:15", "HLA-C06:17", "HLA-C06:18", "HLA-C06:19", "HLA-C06:20", "HLA-C06:21",
    "HLA-C06:22", "HLA-C06:23", "HLA-C06:24", "HLA-C06:25", "HLA-C06:26", "HLA-C06:27", "HLA-C06:28", "HLA-C06:29",
    "HLA-C06:30", "HLA-C06:31", "HLA-C06:32", "HLA-C06:33", "HLA-C06:34", "HLA-C06:35", "HLA-C06:36", "HLA-C06:37",
    "HLA-C06:38", "HLA-C06:39", "HLA-C06:40", "HLA-C06:41", "HLA-C06:42", "HLA-C06:43", "HLA-C06:44", "HLA-C06:45",
    "HLA-C07:01", "HLA-C07:02", "HLA-C07:03", "HLA-C07:04", "HLA-C07:05", "HLA-C07:06", "HLA-C07:07", "HLA-C07:08",
    "HLA-C07:09", "HLA-C07:10", "HLA-C07:11", "HLA-C07:12", "HLA-C07:13", "HLA-C07:14", "HLA-C07:15", "HLA-C07:16",
    "HLA-C07:17", "HLA-C07:18", "HLA-C07:19", "HLA-C07:20", "HLA-C07:21", "HLA-C07:22", "HLA-C07:23", "HLA-C07:24",
    "HLA-C07:25", "HLA-C07:26", "HLA-C07:27", "HLA-C07:28", "HLA-C07:29", "HLA-C07:30", "HLA-C07:31", "HLA-C07:35",
    "HLA-C07:36", "HLA-C07:37", "HLA-C07:38", "HLA-C07:39", "HLA-C07:40", "HLA-C07:41", "HLA-C07:42", "HLA-C07:43",
    "HLA-C07:44", "HLA-C07:45", "HLA-C07:46", "HLA-C07:47", "HLA-C07:48", "HLA-C07:49", "HLA-C07:50", "HLA-C07:51",
    "HLA-C07:52", "HLA-C07:53", "HLA-C07:54", "HLA-C07:56", "HLA-C07:57", "HLA-C07:58", "HLA-C07:59", "HLA-C07:60",
    "HLA-C07:62", "HLA-C07:63", "HLA-C07:64", "HLA-C07:65", "HLA-C07:66", "HLA-C07:67", "HLA-C07:68", "HLA-C07:69",
    "HLA-C07:70", "HLA-C07:71", "HLA-C07:72", "HLA-C07:73", "HLA-C07:74", "HLA-C07:75", "HLA-C07:76", "HLA-C07:77",
    "HLA-C07:78", "HLA-C07:79", "HLA-C07:80", "HLA-C07:81", "HLA-C07:82", "HLA-C07:83", "HLA-C07:84", "HLA-C07:85",
    "HLA-C07:86", "HLA-C07:87", "HLA-C07:88", "HLA-C07:89", "HLA-C07:90", "HLA-C07:91", "HLA-C07:92", "HLA-C07:93",
    "HLA-C07:94", "HLA-C07:95", "HLA-C07:96", "HLA-C07:97", "HLA-C07:99", "HLA-C07:100", "HLA-C07:101", "HLA-C07:102",
    "HLA-C07:103", "HLA-C07:105", "HLA-C07:106", "HLA-C07:107", "HLA-C07:108", "HLA-C07:109", "HLA-C07:110", "HLA-C07:111",
    "HLA-C07:112", "HLA-C07:113", "HLA-C07:114", "HLA-C07:115", "HLA-C07:116", "HLA-C07:117", "HLA-C07:118", "HLA-C07:119",
    "HLA-C07:120", "HLA-C07:122", "HLA-C07:123", "HLA-C07:124", "HLA-C07:125", "HLA-C07:126", "HLA-C07:127", "HLA-C07:128",
    "HLA-C07:129", "HLA-C07:130", "HLA-C07:131", "HLA-C07:132", "HLA-C07:133", "HLA-C07:134", "HLA-C07:135", "HLA-C07:136",
    "HLA-C07:137", "HLA-C07:138", "HLA-C07:139", "HLA-C07:140", "HLA-C07:141", "HLA-C07:142", "HLA-C07:143", "HLA-C07:144",
    "HLA-C07:145", "HLA-C07:146", "HLA-C07:147", "HLA-C07:148", "HLA-C07:149", "HLA-C08:01", "HLA-C08:02", "HLA-C08:03",
    "HLA-C08:04", "HLA-C08:05", "HLA-C08:06", "HLA-C08:07", "HLA-C08:08", "HLA-C08:09", "HLA-C08:10", "HLA-C08:11",
    "HLA-C08:12", "HLA-C08:13", "HLA-C08:14", "HLA-C08:15", "HLA-C08:16", "HLA-C08:17", "HLA-C08:18", "HLA-C08:19",
    "HLA-C08:20", "HLA-C08:21", "HLA-C08:22", "HLA-C08:23", "HLA-C08:24", "HLA-C08:25", "HLA-C08:27", "HLA-C08:28",
    "HLA-C08:29", "HLA-C08:30", "HLA-C08:31", "HLA-C08:32", "HLA-C08:33", "HLA-C08:34", "HLA-C08:35", "HLA-C12:02",
    "HLA-C12:03", "HLA-C12:04", "HLA-C12:05", "HLA-C12:06", "HLA-C12:07", "HLA-C12:08", "HLA-C12:09", "HLA-C12:10",
    "HLA-C12:11", "HLA-C12:12", "HLA-C12:13", "HLA-C12:14", "HLA-C12:15", "HLA-C12:16", "HLA-C12:17", "HLA-C12:18",
    "HLA-C12:19", "HLA-C12:20", "HLA-C12:21", "HLA-C12:22", "HLA-C12:23", "HLA-C12:24", "HLA-C12:25", "HLA-C12:26",
    "HLA-C12:27", "HLA-C12:28", "HLA-C12:29", "HLA-C12:30", "HLA-C12:31", "HLA-C12:32", "HLA-C12:33", "HLA-C12:34",
    "HLA-C12:35", "HLA-C12:36", "HLA-C12:37", "HLA-C12:38", "HLA-C12:40", "HLA-C12:41", "HLA-C12:43", "HLA-C12:44",
    "HLA-C14:02", "HLA-C14:03", "HLA-C14:04", "HLA-C14:05", "HLA-C14:06", "HLA-C14:08", "HLA-C14:09", "HLA-C14:10",
    "HLA-C14:11", "HLA-C14:12", "HLA-C14:13", "HLA-C14:14", "HLA-C14:15", "HLA-C14:16", "HLA-C14:17", "HLA-C14:18",
    "HLA-C14:19", "HLA-C14:20", "HLA-C15:02", "HLA-C15:03", "HLA-C15:04", "HLA-C15:05", "HLA-C15:06", "HLA-C15:07",
    "HLA-C15:08", "HLA-C15:09", "HLA-C15:10", "HLA-C15:11", "HLA-C15:12", "HLA-C15:13", "HLA-C15:15", "HLA-C15:16",
    "HLA-C15:17", "HLA-C15:18", "HLA-C15:19", "HLA-C15:20", "HLA-C15:21", "HLA-C15:22", "HLA-C15:23", "HLA-C15:24",
    "HLA-C15:25", "HLA-C15:26", "HLA-C15:27", "HLA-C15:28", "HLA-C15:29", "HLA-C15:30", "HLA-C15:31", "HLA-C15:33",
    "HLA-C15:34", "HLA-C15:35", "HLA-C16:01", "HLA-C16:02", "HLA-C16:04", "HLA-C16:06", "HLA-C16:07", "HLA-C16:08",
    "HLA-C16:09", "HLA-C16:10", "HLA-C16:11", "HLA-C16:12", "HLA-C16:13", "HLA-C16:14", "HLA-C16:15", "HLA-C16:17",
    "HLA-C16:18", "HLA-C16:19", "HLA-C16:20", "HLA-C16:21", "HLA-C16:22", "HLA-C16:23", "HLA-C16:24", "HLA-C16:25",
    "HLA-C16:26", "HLA-C17:01", "HLA-C17:02", "HLA-C17:03", "HLA-C17:04", "HLA-C17:05", "HLA-C17:06", "HLA-C17:07",
    "HLA-C18:01", "HLA-C18:02", "HLA-C18:03", "Patr-A0101", "Patr-A0201", "Patr-A0301", "Patr-A0302", "Patr-A0401",
    "Patr-A0402", "Patr-A0404", "Patr-A0501", "Patr-A0601", "Patr-A0602", "Patr-A0701", "Patr-A0801", "Patr-A0802",
    "Patr-A0803", "Patr-A0901", "Patr-A0902", "Patr-A1001", "Patr-A1101", "Patr-A1201", "Patr-A1301", "Patr-A1401",
    "Patr-A1501", "Patr-A1502", "Patr-A1601", "Patr-A1701", "Patr-A1702", "Patr-A1703", "Patr-A1801", "Patr-A2301",
    "Patr-A2401", "Patr-B0101", "Patr-B0102", "Patr-B0201", "Patr-B0203", "Patr-B0301", "Patr-B0302", "Patr-B0401",
    "Patr-B0402", "Patr-B0501", "Patr-B0502", "Patr-B0601", "Patr-B0701", "Patr-B0702", "Patr-B0801", "Patr-B0802",
    "Patr-B0901", "Patr-B1001", "Patr-B1101", "Patr-B1102", "Patr-B1202", "Patr-B1301", "Patr-B1401", "Patr-B1601",
    "Patr-B1602", "Patr-B1701", "Patr-B1702", "Patr-B1703", "Patr-B1801", "Patr-B1901", "Patr-B2001", "Patr-B2101",
    "Patr-B2201", "Patr-B2202", "Patr-B2301", "Patr-B2302", "Patr-B2303", "Patr-B2401", "Patr-B2402", "Patr-B2501",
    "Patr-B2601", "Patr-B2701", "Patr-B2801", "Patr-B2901", "Patr-B3001", "Patr-B3501", "Patr-B3601", "Patr-B3701",
    "Patr-C0201", "Patr-C0202", "Patr-C0203", "Patr-C0204", "Patr-C0205", "Patr-C0206", "Patr-C0301", "Patr-C0302",
    "Patr-C0303", "Patr-C0304", "Patr-C0401", "Patr-C0501", "Patr-C0502", "Patr-C0601", "Patr-C0701", "Patr-C0801",
    "Patr-C0901", "Patr-C0902", "Patr-C0903", "Patr-C0904", "Patr-C0905", "Patr-C1001", "Patr-C1101", "Patr-C1201",
    "Patr-C1301", "Patr-C1302", "Patr-C1501", "Patr-C1601", "Mamu-A1:00101", "Mamu-A1:00102", "Mamu-A1:00103", "Mamu-A1:00104",
    "Mamu-A1:00105", "Mamu-A1:00201", "Mamu-A1:00301", "Mamu-A1:00302", "Mamu-A1:00303", "Mamu-A1:00304", "Mamu-A1:00305",
    "Mamu-A1:00306", "Mamu-A1:00307", "Mamu-A1:00308", "Mamu-A1:00310", "Mamu-A1:00401", "Mamu-A1:00402", "Mamu-A1:00403",
    "Mamu-A1:00601", "Mamu-A1:00602", "Mamu-A1:00701", "Mamu-A1:00702", "Mamu-A1:00703", "Mamu-A1:00704", "Mamu-A1:00705",
    "Mamu-A1:00801", "Mamu-A1:01001", "Mamu-A1:01002", "Mamu-A1:01101", "Mamu-A1:01102", "Mamu-A1:01103", "Mamu-A1:01104",
    "Mamu-A1:01201", "Mamu-A1:01601", "Mamu-A1:01801", "Mamu-A1:01802", "Mamu-A1:01803", "Mamu-A1:01804", "Mamu-A1:01805",
    "Mamu-A1:01806", "Mamu-A1:01807", "Mamu-A1:01808", "Mamu-A1:01901", "Mamu-A1:01902", "Mamu-A1:01903", "Mamu-A1:01904",
    "Mamu-A1:01905", "Mamu-A1:01906", "Mamu-A1:01907", "Mamu-A1:02201", "Mamu-A1:02202", "Mamu-A1:02203", "Mamu-A1:02301",
    "Mamu-A1:02302", "Mamu-A1:02501", "Mamu-A1:02502", "Mamu-A1:02601", "Mamu-A1:02602", "Mamu-A1:02603", "Mamu-A1:02801",
    "Mamu-A1:02802", "Mamu-A1:02803", "Mamu-A1:02804", "Mamu-A1:02805", "Mamu-A1:02806", "Mamu-A1:03201", "Mamu-A1:03202",
    "Mamu-A1:03203", "Mamu-A1:03301", "Mamu-A1:04001", "Mamu-A1:04002", "Mamu-A1:04003", "Mamu-A1:04101", "Mamu-A1:04102",
    "Mamu-A1:04201", "Mamu-A1:04301", "Mamu-A1:04501", "Mamu-A1:04801", "Mamu-A1:04901", "Mamu-A1:04902", "Mamu-A1:04903",
    "Mamu-A1:04904", "Mamu-A1:05001", "Mamu-A1:05101", "Mamu-A1:05201", "Mamu-A1:05301", "Mamu-A1:05302", "Mamu-A1:05401",
    "Mamu-A1:05402", "Mamu-A1:05501", "Mamu-A1:05601", "Mamu-A1:05602", "Mamu-A1:05603", "Mamu-A1:05701", "Mamu-A1:05702",
    "Mamu-A1:05901", "Mamu-A1:06001", "Mamu-A1:06101", "Mamu-A1:06301", "Mamu-A1:06501", "Mamu-A1:06601", "Mamu-A1:07301",
    "Mamu-A1:07401", "Mamu-A1:07402", "Mamu-A1:07403", "Mamu-A1:08101", "Mamu-A1:08501", "Mamu-A1:09101", "Mamu-A1:09201",
    "Mamu-A1:10501", "Mamu-A1:10502", "Mamu-A1:10503", "Mamu-A1:10504", "Mamu-A1:10601", "Mamu-A1:10701", "Mamu-A1:10801",
    "Mamu-A1:10901", "Mamu-A1:11001", "Mamu-A1:11101", "Mamu-A1:11201", "Mamu-A1:11301", "Mamu-A2:0101", "Mamu-A2:0102",
    "Mamu-A2:0103", "Mamu-A2:0501", "Mamu-A2:05020", "Mamu-A2:05030", "Mamu-A2:05040", "Mamu-A2:0505", "Mamu-A2:0506",
    "Mamu-A2:0507", "Mamu-A2:0509", "Mamu-A2:0510", "Mamu-A2:0511", "Mamu-A2:0512", "Mamu-A2:0513", "Mamu-A2:0514",
    "Mamu-A2:05150", "Mamu-A2:05160", "Mamu-A2:0517", "Mamu-A2:0518", "Mamu-A2:0519", "Mamu-A2:0520", "Mamu-A2:0521",
    "Mamu-A2:0522", "Mamu-A2:0523", "Mamu-A2:0524", "Mamu-A2:0525", "Mamu-A2:0526", "Mamu-A2:0527", "Mamu-A2:0528",
    "Mamu-A2:0529", "Mamu-A2:0531", "Mamu-A2:05320", "Mamu-A2:0533", "Mamu-A2:0534", "Mamu-A2:0535", "Mamu-A2:0536",
    "Mamu-A2:0537", "Mamu-A2:0538", "Mamu-A2:0539", "Mamu-A2:0540", "Mamu-A2:0541", "Mamu-A2:0542", "Mamu-A2:0543",
    "Mamu-A2:0544", "Mamu-A2:0545", "Mamu-A2:0546", "Mamu-A2:0547", "Mamu-A2:2401", "Mamu-A2:2402", "Mamu-A2:2403",
    "Mamu-A3:1301", "Mamu-A3:1302", "Mamu-A3:1303", "Mamu-A3:1304", "Mamu-A3:1305", "Mamu-A3:1306", "Mamu-A3:1307",
    "Mamu-A3:1308", "Mamu-A3:1309", "Mamu-A3:1310", "Mamu-A3:1311", "Mamu-A3:1312", "Mamu-A3:1313", "Mamu-A4:0101",
    "Mamu-A4:01020", "Mamu-A4:0103", "Mamu-A4:0202", "Mamu-A4:0203", "Mamu-A4:0205", "Mamu-A4:0301", "Mamu-A4:0302",
    "Mamu-A4:1402", "Mamu-A4:14030", "Mamu-A4:1404", "Mamu-A4:1405", "Mamu-A4:1406", "Mamu-A4:1407", "Mamu-A4:1408",
    "Mamu-A4:1409", "Mamu-A5:30010", "Mamu-A5:3002", "Mamu-A5:3003", "Mamu-A5:3004", "Mamu-A5:3005", "Mamu-A5:3006",
    "Mamu-A6:0101", "Mamu-A6:0102", "Mamu-A6:0103", "Mamu-A6:0104", "Mamu-A6:0105", "Mamu-A7:0101", "Mamu-A7:0102",
    "Mamu-A7:0103", "Mamu-A7:0201", "Mamu-AG:01", "Mamu-AG:02011", "Mamu-AG:02012", "Mamu-AG:0202", "Mamu-AG:03011",
    "Mamu-AG:0302", "Mamu-B:00101", "Mamu-B:00102", "Mamu-B:00201", "Mamu-B:00202", "Mamu-B:00301", "Mamu-B:00302",
    "Mamu-B:00401", "Mamu-B:00501", "Mamu-B:00502", "Mamu-B:00601", "Mamu-B:00602", "Mamu-B:00701", "Mamu-B:00702",
    "Mamu-B:00703", "Mamu-B:00704", "Mamu-B:00801", "Mamu-B:01001", "Mamu-B:01101", "Mamu-B:01201", "Mamu-B:01301",
    "Mamu-B:01401", "Mamu-B:01501", "Mamu-B:01502", "Mamu-B:01601", "Mamu-B:01701", "Mamu-B:01702", "Mamu-B:01703",
    "Mamu-B:01801", "Mamu-B:01901", "Mamu-B:01902", "Mamu-B:01903", "Mamu-B:02001", "Mamu-B:02101", "Mamu-B:02102",
    "Mamu-B:02103", "Mamu-B:02201", "Mamu-B:02301", "Mamu-B:02401", "Mamu-B:02501", "Mamu-B:02601", "Mamu-B:02602",
    "Mamu-B:02701", "Mamu-B:02702", "Mamu-B:02703", "Mamu-B:02801", "Mamu-B:02802", "Mamu-B:02803", "Mamu-B:02901",
    "Mamu-B:02902", "Mamu-B:03001", "Mamu-B:03002", "Mamu-B:03003", "Mamu-B:03004", "Mamu-B:03005", "Mamu-B:03101",
    "Mamu-B:03102", "Mamu-B:03103", "Mamu-B:03201", "Mamu-B:03301", "Mamu-B:03401", "Mamu-B:03501", "Mamu-B:03601",
    "Mamu-B:03602", "Mamu-B:03701", "Mamu-B:03801", "Mamu-B:03802", "Mamu-B:03901", "Mamu-B:04001", "Mamu-B:04002",
    "Mamu-B:04101", "Mamu-B:04201", "Mamu-B:04301", "Mamu-B:04401", "Mamu-B:04402", "Mamu-B:04403", "Mamu-B:04404",
    "Mamu-B:04405", "Mamu-B:04501", "Mamu-B:04502", "Mamu-B:04503", "Mamu-B:04504", "Mamu-B:04601", "Mamu-B:04602",
    "Mamu-B:04603", "Mamu-B:04604", "Mamu-B:04605", "Mamu-B:04607", "Mamu-B:04608", "Mamu-B:04609", "Mamu-B:04610",
    "Mamu-B:04611", "Mamu-B:04612", "Mamu-B:04613", "Mamu-B:04614", "Mamu-B:04615", "Mamu-B:04616", "Mamu-B:04617",
    "Mamu-B:04701", "Mamu-B:04702", "Mamu-B:04703", "Mamu-B:04704", "Mamu-B:04705", "Mamu-B:04801", "Mamu-B:04802",
    "Mamu-B:04901", "Mamu-B:05002", "Mamu-B:05101", "Mamu-B:05102", "Mamu-B:05103", "Mamu-B:05104", "Mamu-B:05105",
    "Mamu-B:05201", "Mamu-B:05301", "Mamu-B:05302", "Mamu-B:05401", "Mamu-B:05501", "Mamu-B:05601", "Mamu-B:05602",
    "Mamu-B:05701", "Mamu-B:05702", "Mamu-B:05802", "Mamu-B:05901", "Mamu-B:06001", "Mamu-B:06002", "Mamu-B:06003",
    "Mamu-B:06101", "Mamu-B:06102", "Mamu-B:06103", "Mamu-B:06301", "Mamu-B:06302", "Mamu-B:06401", "Mamu-B:06402",
    "Mamu-B:06501", "Mamu-B:06502", "Mamu-B:06503", "Mamu-B:06601", "Mamu-B:06701", "Mamu-B:06702", "Mamu-B:06801",
    "Mamu-B:06802", "Mamu-B:06803", "Mamu-B:06804", "Mamu-B:06805", "Mamu-B:06901", "Mamu-B:06902", "Mamu-B:06903",
    "Mamu-B:06904", "Mamu-B:07001", "Mamu-B:07002", "Mamu-B:07101", "Mamu-B:07201", "Mamu-B:07202", "Mamu-B:07301",
    "Mamu-B:07401", "Mamu-B:07402", "Mamu-B:07501", "Mamu-B:07502", "Mamu-B:07601", "Mamu-B:07602", "Mamu-B:07701",
    "Mamu-B:07702", "Mamu-B:07801", "Mamu-B:07901", "Mamu-B:07902", "Mamu-B:07903", "Mamu-B:08001", "Mamu-B:08101",
    "Mamu-B:08102", "Mamu-B:08201", "Mamu-B:08202", "Mamu-B:08301", "Mamu-B:08401", "Mamu-B:08501", "Mamu-B:08502",
    "Mamu-B:08601", "Mamu-B:08602", "Mamu-B:08603", "Mamu-B:08701", "Mamu-B:08801", "Mamu-B:08901", "Mamu-B:09001",
    "Mamu-B:09101", "Mamu-B:09102", "Mamu-B:09201", "Mamu-B:09301", "Mamu-B:09401", "Mamu-B:09501", "Mamu-B:09601",
    "Mamu-B:09701", "Mamu-B:09801", "Mamu-B:09901", "Mamu-B:10001", "Mamu-B:10101", "SLA-1:0101", "SLA-1:0201",
    "SLA-1:0202", "SLA-1:0401", "SLA-1:0501", "SLA-1:0601", "SLA-1:0701", "SLA-1:0702", "SLA-1:0801", "SLA-1:1101",
    "SLA-1:1201", "SLA-1:1301", "SLA-2:0101", "SLA-2:0102", "SLA-2:0201", "SLA-2:0202", "SLA-2:0301", "SLA-2:0302",
    "SLA-2:0401", "SLA-2:0402", "SLA-2:0501", "SLA-2:0502", "SLA-2:0601", "SLA-2:0701", "SLA-2:1001", "SLA-2:1002",
    "SLA-2:1101", "SLA-2:1201", "SLA-3:0101", "SLA-3:0301", "SLA-3:0302", "SLA-3:0303", "SLA-3:0304", "SLA-3:0401",
    "SLA-3:0501", "SLA-3:0502", "SLA-3:0503", "SLA-3:0601", "SLA-3:0602", "SLA-3:0701", "SLA-6:0101", "SLA-6:0102",
    "SLA-6:0103", "SLA-6:0104", "SLA-6:0105", "SLA-2:CDY.AA", "SLA-2:HB01", "SLA-2:LWH.AA", "SLA-2:TPK.AA", "SLA-2:YC.AA",
    "SLA-2:YDL.AA", "SLA-2:YDY.AA", "SLA-2:YTH.AA", "H-2-Db", "H-2-Dd", "H-2-Kb", "H-2-Kd", "H-2-Kk", "H-2-Ld",
    "Gogo-B0101", "BoLA-N:00101", "BoLA-N:00102", "BoLA-N:00103", "BoLA-N:00201", "BoLA-N:00301", "BoLA-N:00401",
    "BoLA-N:00402", "BoLA-N:00501", "BoLA-N:00601", "BoLA-N:00602", "BoLA-N:00801", "BoLA-N:00802", "BoLA-N:00901",
    "BoLA-N:00902", "BoLA-N:01001", "BoLA-N:01101", "BoLA-N:01201", "BoLA-N:01301", "BoLA-N:01302", "BoLA-N:01401",
    "BoLA-N:01402", "BoLA-N:01501", "BoLA-N:01502", "BoLA-N:01601", "BoLA-N:01602", "BoLA-N:01701", "BoLA-N:01702",
    "BoLA-N:01801", "BoLA-N:01802", "BoLA-N:01901", "BoLA-N:02001", "BoLA-N:02101", "BoLA-N:02201", "BoLA-N:02301",
    "BoLA-N:02401", "BoLA-N:02402", "BoLA-N:02501", "BoLA-N:02601", "BoLA-N:02602", "BoLA-N:02701", "BoLA-N:02702",
    "BoLA-N:02801", "BoLA-N:02901", "BoLA-N:03001", "BoLA-N:03101", "BoLA-N:03401", "BoLA-N:03501", "BoLA-N:03601",
    "BoLA-N:03701", "BoLA-N:03801", "BoLA-N:03901", "BoLA-N:04001", "BoLA-N:04101", "BoLA-N:04201", "BoLA-N:04301",
    "BoLA-N:04401", "BoLA-N:04501", "BoLA-N:04601", "BoLA-N:04701", "BoLA-N:04801", "BoLA-N:04901", "BoLA-N:05001",
    "BoLA-N:05101", "BoLA-N:05201", "BoLA-N:05301", "BoLA-N:05401", "BoLA-N:05501", "BoLA-N:05601", "BoLA-NC1:00101",
    "BoLA-NC1:00201", "BoLA-NC1:00301", "BoLA-NC1:00401", "BoLA-NC2:00101", "BoLA-NC2:00102", "BoLA-NC3:00101",
    "BoLA-NC4:00101", "BoLA-NC4:00201", "BoLA-HD6", "BoLA-JSP.1", "BoLA-T2c", "BoLA-T2b", "BoLA-T2a", "BoLA-T7",
    "BoLA-D18.4", "BoLA-AW10", "BoLA-T5",
    # New Alleles (Equine & Dog)
    "Eqca-16:00101", "Eqca-1:00101",
    "DLA-8803401", "DLA-8850101", "DLA-8850801"
]

# Grouping Logic for NetMHCpan
NETMHCPAN_SPECIES_ALLELES = {
    "Human": [a for a in NETMHCPAN_ALLELES if a.startswith("HLA-")],
    "Monkey": [a for a in NETMHCPAN_ALLELES if a.startswith("Mamu-")],
    "Chimpanzee": [a for a in NETMHCPAN_ALLELES if a.startswith("Patr-")],
    "Equine (Horse)": [a for a in NETMHCPAN_ALLELES if a.startswith("Eqca-")],
    "Dog": [a for a in NETMHCPAN_ALLELES if a.startswith("DLA-")],
    "Bovine": [a for a in NETMHCPAN_ALLELES if a.startswith("BoLA-")],
    "Gorilla": [a for a in NETMHCPAN_ALLELES if a.startswith("Gogo-")],
    "Mouse": [a for a in NETMHCPAN_ALLELES if a.startswith("H-2-")],
    "Pig": [a for a in NETMHCPAN_ALLELES if a.startswith("SLA-")]
}

# [NetMHCIIpan Alleles]
NETMHCIIPAN_ALLELES = [
    "DRB1*01:01", "DRB1*01:02", "DRB1*01:03", "DRB1*01:04", "DRB1*01:05", "DRB1*01:06", "DRB1*01:07", "DRB1*01:08", "DRB1*01:09", "DRB1*01:10",
    "DRB1*01:100", "DRB1*01:101", "DRB1*01:102", "DRB1*01:103", "DRB1*01:104", "DRB1*01:105", "DRB1*01:106", "DRB1*01:107", "DRB1*01:108", "DRB1*01:109",
    "DRB1*01:10", "DRB1*01:110", "DRB1*01:111", "DRB1*01:112", "DRB1*01:113", "DRB1*01:114", "DRB1*01:115", "DRB1*01:116", "DRB1*01:117", "DRB1*01:118",
    "DRB1*01:119", "DRB1*01:11", "DRB1*01:120", "DRB1*01:121", "DRB1*01:122", "DRB1*01:123", "DRB1*01:124", "DRB1*01:125", "DRB1*01:126", "DRB1*01:127",
    "DRB1*01:128", "DRB1*01:129", "DRB1*01:12", "DRB1*01:130", "DRB1*01:132", "DRB1*01:134", "DRB1*01:135", "DRB1*01:13", "DRB1*01:14", "DRB1*01:15",
    "DRB1*01:16", "DRB1*01:17", "DRB1*01:18", "DRB1*01:19", "DRB1*01:20", "DRB1*01:21", "DRB1*01:22", "DRB1*01:23", "DRB1*01:24", "DRB1*01:25",
    "DRB1*01:26", "DRB1*01:27", "DRB1*01:28", "DRB1*01:29", "DRB1*01:30", "DRB1*01:31", "DRB1*01:32", "DRB1*01:34", "DRB1*01:35", "DRB1*01:36",
    "DRB1*01:37", "DRB1*01:38", "DRB1*01:41", "DRB1*01:42", "DRB1*01:43", "DRB1*01:44", "DRB1*01:45", "DRB1*01:46", "DRB1*01:47", "DRB1*01:48",
    "DRB1*01:49", "DRB1*01:50", "DRB1*01:51", "DRB1*01:53", "DRB1*01:54", "DRB1*01:55", "DRB1*01:56", "DRB1*01:57", "DRB1*01:58", "DRB1*01:59",
    "DRB1*01:60", "DRB1*01:61", "DRB1*01:63", "DRB1*01:64", "DRB1*01:65", "DRB1*01:66", "DRB1*01:67", "DRB1*01:69", "DRB1*01:70", "DRB1*01:71",
    "DRB1*01:72", "DRB1*01:73", "DRB1*01:74", "DRB1*01:75", "DRB1*01:76", "DRB1*01:77", "DRB1*01:78", "DRB1*01:79", "DRB1*01:80", "DRB1*01:81",
    "DRB1*01:82", "DRB1*01:83", "DRB1*01:84", "DRB1*01:85", "DRB1*01:86", "DRB1*01:87", "DRB1*01:88", "DRB1*01:89", "DRB1*01:90", "DRB1*01:91Q",
    "DRB1*01:92", "DRB1*01:93", "DRB1*01:94", "DRB1*01:95", "DRB1*01:96", "DRB1*01:97", "DRB1*01:98", "DRB1*01:99", "DRB1*03:01", "DRB1*03:02",
    "DRB1*03:03", "DRB1*03:04", "DRB1*03:05", "DRB1*03:06", "DRB1*03:07", "DRB1*03:08", "DRB1*03:10", "DRB1*03:11", "DRB1*03:13", "DRB1*03:14",
    "DRB1*03:100", "DRB1*03:101", "DRB1*03:102", "DRB1*03:103", "DRB1*03:104", "DRB1*03:105", "DRB1*03:106", "DRB1*03:107", "DRB1*03:108", "DRB1*03:109",
    "DRB1*03:10", "DRB1*03:110", "DRB1*03:111", "DRB1*03:112", "DRB1*03:113", "DRB1*03:114", "DRB1*03:115", "DRB1*03:116", "DRB1*03:117", "DRB1*03:118",
    "DRB1*03:119", "DRB1*03:11", "DRB1*03:120", "DRB1*03:121", "DRB1*03:122", "DRB1*03:123", "DRB1*03:124", "DRB1*03:125", "DRB1*03:126", "DRB1*03:127",
    "DRB1*03:128", "DRB1*03:129", "DRB1*03:130", "DRB1*03:131", "DRB1*03:132", "DRB1*03:133", "DRB1*03:134", "DRB1*03:135", "DRB1*03:136", "DRB1*03:137",
    "DRB1*03:138", "DRB1*03:139", "DRB1*03:13", "DRB1*03:140", "DRB1*03:141", "DRB1*03:142", "DRB1*03:143", "DRB1*03:144", "DRB1*03:145", "DRB1*03:146",
    "DRB1*03:147", "DRB1*03:148", "DRB1*03:149", "DRB1*03:14", "DRB1*03:150", "DRB1*03:151", "DRB1*03:152", "DRB1*03:153", "DRB1*03:154", "DRB1*03:155",
    "DRB1*03:157", "DRB1*03:158", "DRB1*03:159", "DRB1*03:15", "DRB1*03:160", "DRB1*03:161", "DRB1*03:162", "DRB1*03:163", "DRB1*03:164", "DRB1*03:165",
    "DRB1*03:166", "DRB1*03:167", "DRB1*03:168", "DRB1*03:169", "DRB1*03:16", "DRB1*03:170", "DRB1*03:171", "DRB1*03:172", "DRB1*03:173", "DRB1*03:175",
    "DRB1*03:176", "DRB1*03:177", "DRB1*03:178", "DRB1*03:179", "DRB1*03:17", "DRB1*03:180", "DRB1*03:181", "DRB1*03:182", "DRB1*03:183", "DRB1*03:184",
    "DRB1*03:185", "DRB1*03:186", "DRB1*03:187", "DRB1*03:188", "DRB1*03:18", "DRB1*03:190", "DRB1*03:191", "DRB1*03:192", "DRB1*03:193", "DRB1*03:194",
    "DRB1*03:195", "DRB1*03:19", "DRB1*03:20", "DRB1*03:21", "DRB1*03:22", "DRB1*03:23",
    "DRB1*03:24", "DRB1*03:25", "DRB1*03:26", "DRB1*03:27", "DRB1*03:28", "DRB1*03:29", "DRB1*03:30", "DRB1*03:31", "DRB1*03:32", "DRB1*03:33",
    "DRB1*03:34", "DRB1*03:35", "DRB1*03:36", "DRB1*03:37", "DRB1*03:38", "DRB1*03:39", "DRB1*03:40", "DRB1*03:41", "DRB1*03:42", "DRB1*03:43",
    "DRB1*03:44", "DRB1*03:45", "DRB1*03:46", "DRB1*03:47", "DRB1*03:48", "DRB1*03:49", "DRB1*03:50", "DRB1*03:51", "DRB1*03:52", "DRB1*03:53",
    "DRB1*03:54", "DRB1*03:55", "DRB1*03:56", "DRB1*03:57", "DRB1*03:58", "DRB1*03:59", "DRB1*03:60", "DRB1*03:61", "DRB1*03:62", "DRB1*03:63",
    "DRB1*03:64", "DRB1*03:65", "DRB1*03:66", "DRB1*03:69", "DRB1*03:70", "DRB1*03:71", "DRB1*03:72", "DRB1*03:73", "DRB1*03:74", "DRB1*03:75",
    "DRB1*03:76", "DRB1*03:77", "DRB1*03:78", "DRB1*03:79", "DRB1*03:80", "DRB1*03:81", "DRB1*03:82", "DRB1*03:83", "DRB1*03:84", "DRB1*03:85",
    "DRB1*03:86", "DRB1*03:87", "DRB1*03:88", "DRB1*03:89", "DRB1*03:90", "DRB1*03:91", "DRB1*03:92", "DRB1*03:93", "DRB1*03:94", "DRB1*03:95",
    "DRB1*03:96", "DRB1*03:97", "DRB1*03:98", "DRB1*03:99", "DRB1*04:01", "DRB1*04:02", "DRB1*04:03", "DRB1*04:04",
    "DRB1*04:05", "DRB1*04:06", "DRB1*04:07", "DRB1*04:08", "DRB1*04:09", "DRB1*04:10", "DRB1*04:11", "DRB1*04:12", "DRB1*04:13", "DRB1*04:14",
    "DRB3*01:01", "DRB3*01:04", "DRB3*01:05", "DRB3*01:08", "DRB3*01:09", "DRB3*01:100", "DRB3*01:11", "DRB3*01:12", "DRB3*01:13", "DRB3*01:14",
    "DRB3*01:15", "DRB3*01:16", "DRB3*01:17", "DRB3*01:18", "DRB3*01:19", "DRB3*01:20", "DRB3*01:21", "DRB3*01:22", "DRB3*01:23", "DRB3*01:24",
    "DRB3*01:25", "DRB3*01:27", "DRB3*01:28", "DRB3*01:29", "DRB3*01:30", "DRB3*01:31", "DRB3*01:32", "DRB3*01:33", "DRB3*01:34", "DRB3*01:35",
    "DRB3*01:36", "DRB3*01:37", "DRB3*01:38", "DRB3*01:39", "DRB3*01:41", "DRB3*01:42", "DRB3*01:43", "DRB3*01:44", "DRB3*01:45", "DRB3*01:46",
    "DRB3*01:47", "DRB3*01:48", "DRB3*01:49", "DRB3*01:50", "DRB3*01:51", "DRB3*01:52", "DRB3*01:53", "DRB3*01:54", "DRB3*01:55", "DRB3*01:56",
    "DRB3*01:57", "DRB3*01:58", "DRB3*01:59", "DRB3*01:60", "DRB3*01:61", "DRB3*01:62", "DRB3*01:63", "DRB3*01:64", "DRB3*01:65", "DRB3*01:66",
    "DRB3*01:67", "DRB3*01:68", "DRB3*01:69", "DRB3*01:70", "DRB3*01:71", "DRB3*01:72", "DRB3*01:74", "DRB3*01:75", "DRB3*01:76", "DRB3*01:78",
    "DRB3*01:79", "DRB3*01:80", "DRB3*01:82", "DRB3*01:83", "DRB3*01:84", "DRB3*01:85", "DRB3*01:86", "DRB3*01:87", "DRB3*01:88", "DRB3*01:89",
    "DRB3*01:90", "DRB3*01:91", "DRB3*01:92", "DRB3*01:93", "DRB3*01:94", "DRB3*01:95", "DRB3*01:96", "DRB3*01:98", "DRB3*01:99", "DRB3*02:01",
    "DRB3*02:02", "DRB3*02:04", "DRB3*02:05", "DRB3*02:09", "DRB3*02:100", "DRB3*02:101", "DRB3*02:102", "DRB3*02:103", "DRB3*02:104", "DRB3*02:105",
    "DRB3*02:106", "DRB3*02:107", "DRB3*02:108", "DRB3*02:10", "DRB3*02:110", "DRB3*02:111", "DRB3*02:112", "DRB3*02:113", "DRB3*02:114", "DRB3*02:115",
    "DRB3*02:116", "DRB3*02:117", "DRB3*02:118", "DRB3*02:119", "DRB3*02:11", "DRB3*02:120", "DRB3*02:122", "DRB3*02:123", "DRB3*02:124", "DRB3*02:126",
    "DRB3*02:127", "DRB3*02:128", "DRB3*02:129", "DRB3*02:12", "DRB3*02:130", "DRB3*02:131", "DRB3*02:132", "DRB3*02:133", "DRB3*02:134", "DRB3*02:135",
    "DRB3*02:136", "DRB3*02:138", "DRB3*02:139", "DRB3*02:13", "DRB3*02:140", "DRB3*02:141", "DRB3*02:142", "DRB3*02:143", "DRB3*02:144", "DRB3*02:146",
    "DRB3*02:147", "DRB3*02:148", "DRB3*02:149", "DRB3*02:14", "DRB3*02:150", "DRB3*02:151", "DRB3*02:152", "DRB3*02:153", "DRB3*02:154", "DRB3*02:155",
    "DRB3*02:156", "DRB3*02:157", "DRB3*02:158", "DRB3*02:159", "DRB3*02:15", "DRB3*02:160", "DRB3*02:161", "DRB3*02:162", "DRB3*02:163", "DRB3*02:164",
    "DRB3*02:166", "DRB3*02:167", "DRB3*02:168", "DRB3*02:169", "DRB3*02:16", "DRB3*02:170", "DRB3*02:171", "DRB3*02:172", "DRB3*02:173", "DRB3*02:174",
    "DRB3*02:175", "DRB3*02:176", "DRB3*02:177", "DRB3*02:178", "DRB3*02:17", "DRB3*02:18", "DRB3*02:19", "DRB3*02:20", "DRB3*02:21", "DRB3*02:22",
    "DRB3*02:23", "DRB3*02:24", "DRB3*02:25", "DRB3*02:26", "DRB3*02:27", "DRB3*02:28", "DRB3*02:30", "DRB3*02:31", "DRB3*02:32", "DRB3*02:33",
    "DRB3*02:34", "DRB3*02:35", "DRB3*02:36", "DRB3*02:37", "DRB3*02:38", "DRB3*02:39", "DRB3*02:40", "DRB3*02:41", "DRB3*02:42", "DRB3*02:43",
    "DRB3*02:44", "DRB3*02:45", "DRB3*02:46", "DRB3*02:47", "DRB3*02:48", "DRB3*02:49", "DRB3*02:50", "DRB3*02:51", "DRB3*02:52", "DRB3*02:53",
    "DRB3*02:54", "DRB3*02:56", "DRB3*02:57", "DRB3*02:58", "DRB3*02:59", "DRB3*02:60", "DRB3*02:61Q", "DRB3*02:62", "DRB3*02:63", "DRB3*02:64",
    "DRB3*02:65", "DRB3*02:66", "DRB3*02:68", "DRB3*02:69", "DRB3*02:70", "DRB3*02:71", "DRB3*02:72", "DRB3*02:73", "DRB3*02:74", "DRB3*02:75",
    "DRB3*02:76", "DRB3*02:77", "DRB3*02:78", "DRB3*02:79", "DRB3*02:81", "DRB3*02:82", "DRB3*02:83", "DRB3*02:84", "DRB3*02:85", "DRB3*02:86",
    "DRB3*02:87", "DRB3*02:88", "DRB3*02:89", "DRB3*02:90", "DRB3*02:91", "DRB3*02:92", "DRB3*02:93", "DRB3*02:94", "DRB3*02:96", "DRB3*02:97",
    "DRB3*02:98", "DRB3*02:99", "DRB3*03:01", "DRB3*03:03", "DRB3*03:04", "DRB3*03:05", "DRB3*03:06", "DRB3*03:07", "DRB3*03:08", "DRB3*03:09",
    "DRB3*03:10", "DRB3*03:11", "DRB3*03:12", "DRB3*03:13", "DRB3*03:14", "DRB3*03:15", "DRB3*03:16", "DRB3*03:17", "DRB3*03:18", "DRB3*03:19",
    "DRB3*03:20", "DRB3*03:21", "DRB3*03:23", "DRB3*03:24", "DRB3*03:25", "DRB3*03:26", "DRB3*03:27", "DRB3*03:28", "DRB3*03:29", "DRB3*03:31",
    "DRB3*03:32", "DRB3*03:33", "DRB3*03:34", "DRB3*03:35", "DRB3*03:36", "DRB3*03:37", "DRB3*03:38", "DRB3*03:39", "DRB3*03:40", "DRB3*03:41",
    "DRB3*03:42", "DRB3*03:43", "DRB3*03:44", "DRB3*03:45", "DRB3*03:46", "DRB3*03:47", "DRB3*03:48", "DRB3*03:49", "DRB3*03:50", "DRB3*03:51",
    "DRB3*03:52", "DRB3*03:53", "DRB3*03:54", "DRB3*03:55", "DRB4*01:01", "DRB4*01:02", "DRB4*01:03", "DRB4*01:04", "DRB4*01:06", "DRB4*01:07",
    "DRB4*01:08", "DRB4*01:09", "DRB4*01:100", "DRB4*01:101", "DRB4*01:102", "DRB4*01:103", "DRB4*01:104", "DRB4*01:105", "DRB4*01:106", "DRB4*01:107",
    "DRB4*01:109", "DRB4*01:10", "DRB4*01:110", "DRB4*01:111", "DRB4*01:112", "DRB4*01:114", "DRB4*01:116", "DRB4*01:117", "DRB4*01:118", "DRB4*01:119",
    "DRB4*01:11", "DRB4*01:120", "DRB4*01:122", "DRB4*01:123", "DRB4*01:124", "DRB4*01:125", "DRB4*01:126", "DRB4*01:127", "DRB4*01:129", "DRB4*01:12",
    "DRB4*01:130", "DRB4*01:131", "DRB4*01:132", "DRB4*01:133", "DRB4*01:134", "DRB4*01:135", "DRB4*01:136", "DRB4*01:137", "DRB4*01:138", "DRB4*01:139",
    "DRB4*01:13", "DRB4*01:140", "DRB4*01:141", "DRB4*01:142", "DRB4*01:143", "DRB4*01:144", "DRB4*01:146", "DRB4*01:147", "DRB4*01:148", "DRB4*01:150",
    "DRB4*01:151", "DRB4*01:152", "DRB4*01:153", "DRB4*01:154", "DRB4*01:155", "DRB4*01:156", "DRB4*01:157", "DRB4*01:15", "DRB4*01:17", "DRB4*01:18",
    "DRB4*01:19", "DRB4*01:20", "DRB4*01:21", "DRB4*01:22", "DRB4*01:23", "DRB4*01:24", "DRB4*01:25", "DRB4*01:26", "DRB4*01:27", "DRB4*01:28",
    "DRB4*01:29", "DRB4*01:30", "DRB4*01:31", "DRB4*01:32", "DRB4*01:33", "DRB4*01:34", "DRB4*01:35", "DRB4*01:36", "DRB4*01:37", "DRB4*01:39",
    "DRB4*01:40", "DRB4*01:41", "DRB4*01:42", "DRB4*01:43", "DRB4*01:44", "DRB4*01:45", "DRB4*01:46", "DRB4*01:47", "DRB4*01:48", "DRB4*01:49",
    "DRB4*01:50", "DRB4*01:51", "DRB4*01:52", "DRB4*01:53", "DRB4*01:54", "DRB4*01:55", "DRB4*01:58", "DRB4*01:59", "DRB4*01:60", "DRB4*01:62",
    "DRB4*01:63", "DRB4*01:64", "DRB4*01:66", "DRB4*01:67", "DRB4*01:68", "DRB4*01:69", "DRB4*01:70", "DRB4*01:72", "DRB4*01:73", "DRB4*01:74",
    "DRB4*01:75", "DRB4*01:76", "DRB4*01:77", "DRB4*01:78", "DRB4*01:79", "DRB4*01:81", "DRB4*01:82", "DRB4*01:83", "DRB4*01:85", "DRB4*01:86",
    "DRB4*01:87", "DRB4*01:88", "DRB4*01:89", "DRB4*01:90", "DRB4*01:91", "DRB4*01:92", "DRB4*01:93", "DRB4*01:94", "DRB4*01:95", "DRB4*01:96",
    "DRB4*01:97", "DRB4*01:98", "DRB4*01:99", "DRB5*01:01", "DRB5*01:02", "DRB5*01:03", "DRB5*01:04", "DRB5*01:05", "DRB5*01:06", "DRB5*01:08N",
    "DRB5*01:08", "DRB5*01:100", "DRB5*01:102", "DRB5*01:103", "DRB5*01:104", "DRB5*01:105", "DRB5*01:106", "DRB5*01:107", "DRB5*01:108", "DRB5*01:109",
    "DRB5*01:110", "DRB5*01:111", "DRB5*01:112", "DRB5*01:113", "DRB5*01:114", "DRB5*01:115", "DRB5*01:116", "DRB5*01:117", "DRB5*01:118", "DRB5*01:119",
    "DRB5*01:11", "DRB5*01:12", "DRB5*01:13", "DRB5*01:14", "DRB5*01:15", "DRB5*01:16", "DRB5*01:17", "DRB5*01:18", "DRB5*01:19", "DRB5*01:20",
    "DRB5*01:21", "DRB5*01:22", "DRB5*01:23", "DRB5*01:24", "DRB5*01:25", "DRB5*01:26", "DRB5*01:28", "DRB5*01:29", "DRB5*01:30", "DRB5*01:31",
    "DRB5*01:32", "DRB5*01:33", "DRB5*01:34", "DRB5*01:35", "DRB5*01:36", "DRB5*01:37", "DRB5*01:38", "DRB5*01:39", "DRB5*01:40", "DRB5*01:41",
    "DRB5*01:42", "DRB5*01:43", "DRB5*01:44", "DRB5*01:45", "DRB5*01:46", "DRB5*01:47", "DRB5*01:50", "DRB5*01:51", "DRB5*01:54", "DRB5*01:55",
    "DRB5*01:56", "DRB5*01:57", "DRB5*01:59", "DRB5*01:60", "DRB5*01:61", "DRB5*01:62", "DRB5*01:63", "DRB5*01:64", "DRB5*01:65", "DRB5*01:66",
    "DRB5*01:69", "DRB5*01:70", "DRB5*01:72", "DRB5*01:73", "DRB5*01:74", "DRB5*01:75", "DRB5*01:76", "DRB5*01:77", "DRB5*01:78", "DRB5*01:80",
    "DRB5*01:82", "DRB5*01:84", "DRB5*01:85", "DRB5*01:86", "DRB5*01:87", "DRB5*01:88", "DRB5*01:89", "DRB5*01:90", "DRB5*01:91", "DRB5*01:93",
    "DRB5*01:94", "DRB5*01:95", "DRB5*01:96", "DRB5*01:97", "DRB5*01:98", "DRB5*01:99", "DRB5*02:02", "DRB5*02:03", "DRB5*02:04", "DRB5*02:05",
    "DRB5*02:06", "DRB5*02:07", "DRB5*02:08", "DRB5*02:09", "DRB5*02:10", "DRB5*02:11", "DRB5*02:12", "DRB5*02:13", "DRB5*02:14", "DRB5*02:15",
    "DRB5*02:16", "DRB5*02:17", "DRB5*02:18", "DRB5*02:20", "DRB5*02:21", "DRB5*02:22", "DRB5*02:23", "DRB5*02:24", "DRB5*02:27", "DRB5*02:28",
    "DRB5*02:29", "DRB5*02:30", "DRB5*02:31", "H-2-IAb", "H-2-IAd", "H-2-IAk", "H-2-IAq", "H-2-IAs", "H-2-IAu", "H-2-IEd", "H-2-IEk", 
    "BoLA-DRB3*001:01", "BoLA-DRB3*001:03", "BoLA-DRB3*002:01",
    "BoLA-DRB3*002:02", "BoLA-DRB3*003:01", "BoLA-DRB3*003:02:01", "BoLA-DRB3*003:03", "BoLA-DRB3*004:01", "BoLA-DRB3*004:02", "BoLA-DRB3*004:03",
    "BoLA-DRB3*005:01", "BoLA-DRB3*005:02", "BoLA-DRB3*005:03", "BoLA-DRB3*005:04", "BoLA-DRB3*005:05", "BoLA-DRB3*005:06", "BoLA-DRB3*005:07",
    "BoLA-DRB3*005:08", "BoLA-DRB3*006:01", "BoLA-DRB3*007:01", "BoLA-DRB3*007:02", "BoLA-DRB3*007:03", "BoLA-DRB3*007:04", "BoLA-DRB3*007:05",
    "BoLA-DRB3*007:06", "BoLA-DRB3*008:01", "BoLA-DRB3*008:02", "BoLA-DRB3*009:01", "BoLA-DRB3*009:02", "BoLA-DRB3*009:03", "BoLA-DRB3*009:04",
    "BoLA-DRB3*010:01", "BoLA-DRB3*010:02", "BoLA-DRB3*010:03", "BoLA-DRB3*010:04", "BoLA-DRB3*010:05", "BoLA-DRB3*011:01", "BoLA-DRB3*011:02",
    "BoLA-DRB3*011:03", "BoLA-DRB3*011:04", "BoLA-DRB3*011:05", "BoLA-DRB3*011:06", "BoLA-DRB3*012:01", "BoLA-DRB3*012:02", "BoLA-DRB3*012:03",
    "BoLA-DRB3*013:01", "BoLA-DRB3*013:02", "BoLA-DRB3*013:03", "BoLA-DRB3*013:04", "BoLA-DRB3*014:01", "BoLA-DRB3*014:01:01", "BoLA-DRB3*014:01:02",
    "BoLA-DRB3*014:02", "BoLA-DRB3*014:03", "BoLA-DRB3*014:04", "BoLA-DRB3*015:01", "BoLA-DRB3*015:02", "BoLA-DRB3*015:03", "BoLA-DRB3*015:04",
    "BoLA-DRB3*015:05", "BoLA-DRB3*015:06", "BoLA-DRB3*015:07", "BoLA-DRB3*016:01", "BoLA-DRB3*016:02", "BoLA-DRB3*016:03", "BoLA-DRB3*017:01",
    "BoLA-DRB3*017:02", "BoLA-DRB3*017:03", "BoLA-DRB3*017:04", "BoLA-DRB3*018:01", "BoLA-DRB3*018:02", "BoLA-DRB3*018:03", "BoLA-DRB3*018:04",
    "BoLA-DRB3*019:01", "BoLA-DRB3*019:02", "BoLA-DRB3*019:03", "BoLA-DRB3*019:04", "BoLA-DRB3*020:01:01", "BoLA-DRB3*020:01:02", "BoLA-DRB3*020:02",
    "BoLA-DRB3*020:03", "BoLA-DRB3*020:04", "BoLA-DRB3*020:05", "BoLA-DRB3*020:08", "BoLA-DRB3*020:09", "BoLA-DRB3*020:10", "BoLA-DRB3*020:11",
    "BoLA-DRB3*020:12", "BoLA-DRB3*020:13", "BoLA-DRB3*020:14", "BoLA-DRB3*021:01", "BoLA-DRB3*021:02", "BoLA-DRB3*021:03", "BoLA-DRB3*022:01",
    "BoLA-DRB3*022:02", "BoLA-DRB3*022:03", "BoLA-DRB3*022:04", "BoLA-DRB3*022:05", "BoLA-DRB3*022:06", "BoLA-DRB3*022:07", "BoLA-DRB3*022:08",
    "BoLA-DRB3*022:09", "BoLA-DRB3*022:10", "BoLA-DRB3*022:11", "BoLA-DRB3*022:12", "BoLA-DRB3*022:13", "BoLA-DRB3*022:14", "BoLA-DRB3*022:15",
    "BoLA-DRB3*023:01", "BoLA-DRB3*024:01", "BoLA-DRB3*024:02", "BoLA-DRB3*024:03", "BoLA-DRB3*024:04", "BoLA-DRB3*024:05", "BoLA-DRB3*024:07",
    "BoLA-DRB3*024:08", "BoLA-DRB3*024:09", "BoLA-DRB3*024:10", "BoLA-DRB3*024:11", "BoLA-DRB3*024:12", "BoLA-DRB3*024:13", "BoLA-DRB3*024:14",
    "BoLA-DRB3*024:15", "BoLA-DRB3*024:16", "BoLA-DRB3*024:17", "BoLA-DRB3*024:18", "BoLA-DRB3*024:19", "BoLA-DRB3*024:20", "BoLA-DRB3*024:21",
    "BoLA-DRB3*024:22", "BoLA-DRB3*024:23", "BoLA-DRB3*024:24", "BoLA-DRB3*024:25", "BoLA-DRB3*024:26", "BoLA-DRB3*024:27", "BoLA-DRB3*024:28",
    "BoLA-DRB3*024:29", "BoLA-DRB3*024:30", "BoLA-DRB3*024:31", "BoLA-DRB3*024:32", "BoLA-DRB3*025:01:01", "BoLA-DRB3*025:01:02", "BoLA-DRB3*025:02",
    "BoLA-DRB3*026:01", "BoLA-DRB3*027:01", "BoLA-DRB3*027:02", "BoLA-DRB3*027:03", "BoLA-DRB3*027:04", "BoLA-DRB3*027:05", "BoLA-DRB3*027:06",
    "BoLA-DRB3*027:07", "BoLA-DRB3*027:08", "BoLA-DRB3*027:09", "BoLA-DRB3*027:10", "BoLA-DRB3*027:11", "BoLA-DRB3*027:12", "BoLA-DRB3*027:13",
    "BoLA-DRB3*027:14", "BoLA-DRB3*027:15", "BoLA-DRB3*027:16", "BoLA-DRB3*027:17", "BoLA-DRB3*027:18", "BoLA-DRB3*027:19", "BoLA-DRB3*027:20",
    "BoLA-DRB3*027:21", "BoLA-DRB3*028:01", "BoLA-DRB3*028:02", "BoLA-DRB3*028:03", "BoLA-DRB3*028:04", "BoLA-DRB3*028:05", "BoLA-DRB3*028:06",
    "BoLA-DRB3*029:01", "BoLA-DRB3*029:02", "BoLA-DRB3*030:01", "BoLA-DRB3*030:02", "BoLA-DRB3*030:22", "BoLA-DRB3*031:01", "BoLA-DRB3*031:02",
    "BoLA-DRB3*031:03", "BoLA-DRB3*031:04", "BoLA-DRB3*032:01", "BoLA-DRB3*032:02", "BoLA-DRB3*032:03", "BoLA-DRB3*032:04", "BoLA-DRB3*033:01",
    "BoLA-DRB3*034:01", "BoLA-DRB3*034:02", "BoLA-DRB3*034:03", "BoLA-DRB3*035:01", "BoLA-DRB3*036:01", "BoLA-DRB3*037:01", "BoLA-DRB3*038:01",
    "BoLA-DRB3*039:01", "BoLA-DRB3*040:01", "BoLA-DRB3*040:02", "BoLA-DRB3*041:01", "BoLA-DRB3*042:01", "BoLA-DRB3*043:01", "BoLA-DRB3*043:02",
    "BoLA-DRB3*043:03", "BoLA-DRB3*044:01", "BoLA-DRB3*045:01", "BoLA-DRB3*046:01:01", "BoLA-DRB3*047:01", "BoLA-DRB3*048:01", "BoLA-DRB3*048:02",
    "BoLA-DRB3*049:01", "BoLA-DRB3*050:01", "BoLA-DRB3*050:01:01", "BoLA-DRB3*051:01", "BoLA-DRB3*057:01", "BoLA-DRB3*057:02", "BoLA-DRB3*058:01",
    "BoLA-DRB3*059:01", "BoLA-DRB3*060:01", "BoLA-DRB3*061:01", "BoLA-DRB3*062:01", "BoLA-DRB3*063:01", "BoLA-DRB3*064:01", "BoLA-DRB3*064:02",
    "BoLA-DRB3*064:03", "BoLA-DRB3*065:01", "BoLA-DRB3*066:01", "BoLA-DRB3*067:01", "BoLA-DRB3*068:01", "BoLA-DRB3*069:01", "BoLA-DRB3*070:01",
    "BoLA-DRB3*071:01", "BoLA-DRB3*072:01", "BoLA-DRB3*073:01", "BoLA-DRB3*074:01", "BoLA-DRB3*075:01", "BoLA-DRB3*075:02", "BoLA-DRB3*075:03",
    "BoLA-DRB3*076:01", "BoLA-DRB3*077:01", "BoLA-DRB3*077:02", "BoLA-DRB3*078:01", "BoLA-DRB3*079:01", "BoLA-DRB3*080:01", "BoLA-DRB3*081:01",
    "BoLA-DRB3*081:02", "BoLA-DRB3*081:03", "BoLA-DRB3*082:01", "BoLA-DRB3*083:01", "BoLA-DRB3*084:01", "BoLA-DRB3*085:01", "BoLA-DRB3*085:02",
    "BoLA-DRB3*086:01", "BoLA-DRB3*086:02", "BoLA-DRB3*086:03", "BoLA-DRB3*086:04", "BoLA-DRB3*087:01", "BoLA-DRB3*087:02", "BoLA-DRB3*087:03",
    "BoLA-DRB3*087:04", "BoLA-DRB3*088:01", "BoLA-DRB3*088:02", "BoLA-DRB3*089:01", "BoLA-DRB3*090:01", "BoLA-DRB3*090:02", "BoLA-DRB3*090:03",
    "BoLA-DRB3*090:04", "BoLA-DRB3*090:05", "BoLA-DRB3*091:01", "BoLA-DRB3*092:01", "BoLA-DRB3*093:01", "BoLA-DRB3*094:01", "BoLA-DRB3*094:02",
    "BoLA-DRB3*094:03", "BoLA-DRB3*095:01", "BoLA-DRB3*096:01", "BoLA-DRB3*097:01", "BoLA-DRB3*097:02", "BoLA-DRB3*097:03", "BoLA-DRB3*097:04",
    "BoLA-DRB3*097:05", "BoLA-DRB3*097:06", "BoLA-DRB3*098:01", "BoLA-DRB3*099:01", "BoLA-DRB3*099:02", "BoLA-DRB3*100:01", "BoLA-DRB3*100:02",
    "BoLA-DRB3*100:03", "BoLA-DRB3*100:04", "BoLA-DRB3*100:05", "BoLA-DRB3*100:06", "BoLA-DRB3*100:07", "BoLA-DRB3*100:08", "BoLA-DRB3*101:01",
    "BoLA-DRB3*102:01", "BoLA-DRB3*103:01", "BoLA-DRB3*104:01", "BoLA-DRB3*105:01", "BoLA-DRB3*105:02", "BoLA-DRB3*105:03", "BoLA-DRB3*106:01",
    "BoLA-DRB3*107:01", "BoLA-DRB3*107:02", "BoLA-DRB3*107:03", "BoLA-DRB3*108:01", "BoLA-DRB3*109:01", "BoLA-DRB3*110:01", "BoLA-DRB3*111:01",
    "BoLA-DRB3*112:01", "BoLA-DRB3*112:02", "BoLA-DRB3*112:03", "BoLA-DRB3*113:01", "BoLA-DRB3*114:01", "BoLA-DRB3*114:02", "BoLA-DRB3*115:01",
    "BoLA-DRB3*116:01", "BoLA-DRB3*116:02", "BoLA-DRB3*116:03", "BoLA-DRB3*117:01", "BoLA-DRB3*118:01", "BoLA-DRB3*119:01", "BoLA-DRB3*120:01",
    "BoLA-DRB3*121:01", "BoLA-DRB3*121:02", "BoLA-DRB3*122:01", "BoLA-DRB3*123:01", "BoLA-DRB3*124:01", "BoLA-DRB3*125:01", "BoLA-DRB3*126:01",
    "BoLA-DRB3*127:01", "BoLA-DRB3*128:01", "BoLA-DRB3*129:01", "BoLA-DRB3*130:01", "BoLA-DRB3*131:01", "BoLA-DRB3*132:01", "BoLA-DRB3*133:01",
    "BoLA-DRB3*134:01", "BoLA-DRB3*135:01", "BoLA-DRB3*136:01", "BoLA-DRB3*137:01", "BoLA-DRB3*138:01", "BoLA-DRB3*139:01", "BoLA-DRB3*140:01",
    "BoLA-DRB3*141:01", "BoLA-DRB3*142:01", "BoLA-DRB3*143:01", "BoLA-DRB3*144:01", "BoLA-DRB3*145:01", "BoLA-DRB3*146:01", "BoLA-DRB3*147:01",
    "BoLA-DRB3*148:01", "BoLA-DRB3*149:01", "BoLA-DRB3*150:01", "BoLA-DRB3*151:01", "BoLA-DRB3*152:01", "BoLA-DRB3*153:01", "BoLA-DRB3*154:01",
    "BoLA-DRB3*154:02", "BoLA-DRB3*155:01", "BoLA-DRB3*156:01", "BoLA-DRB3*157:01", "BoLA-DRB3*158:01", "BoLA-DRB3*159:01", "BoLA-DRB3*160:01",
    "BoLA-DRB3*161:01", "BoLA-DRB3*162:01", "BoLA-DRB3*163:01", "BoLA-DRB3*164:01", "BoLA-DRB3*165:01"
]

# Grouping Logic for NetMHCIIpan
NETMHCIIPAN_SPECIES_ALLELES = {
    "Human": [a for a in NETMHCIIPAN_ALLELES if a.startswith("DR") or a.startswith("DQ") or a.startswith("DP")],
    "Mouse": [a for a in NETMHCIIPAN_ALLELES if a.startswith("H-2-")],
    "Bovine": [a for a in NETMHCIIPAN_ALLELES if a.startswith("BoLA")]
}

# =============================================================================
# 3. PIPELINE CONSTANTS
# =============================================================================

# --- Output Configuration ---
SAVE_INTERMEDIATE_FILES = False
PROJECT_METADATA_FILENAME = "project_data.json"

class PipelineSettings:
    # Maps the Label shown in UI to the Keyword used for filtering
    SPECIES_MAP = {
        "Theileria parva (THEPA)": "THEPA",
        "Human (HUMAN)": "HUMAN",
        "Bovine (BOVIN)": "BOVIN",
        "Mouse (MOUSE)": "MOUSE",
        "Bacteria (BACT)": "BACT"
    }

# =============================================================================
# 4. UTILS
# =============================================================================
def check_paths():
    """Report the resolved configuration and warn about anything missing."""
    print("✅ Configuration Loaded.")
    print(f"   Base: {BASE_DIR}")
    print(f"   App:  {PROJECT_ROOT}")
    if VEDA_PATHS_SOURCE:
        print(f"   Paths from: {VEDA_PATHS_SOURCE}")
    else:
        print("   Paths: auto-detected (no veda_paths.json found)")
        print("   -> Run ./install.sh to generate it, or ./install.sh --only configure")

    if not (WEB_DIST / "index.html").exists():
        print(f"⚠️ WARNING: the built client is not at {WEB_DIST}")
        print("   -> Build it with: cd web && npm ci && npm run build")

    interpreters = [
        ("UI (streamlit)", UI_PYTHON),
        ("DeepTMHMM", TMHMM_PYTHON),
        ("Shared tools", TOOL_PYTHON),
        ("IFNEpitope", IFNEPITOPE_PYTHON),
        ("IL2Pred", IL2PRED_PYTHON),
    ]
    print("   Interpreters:")
    for label, path in interpreters:
        mark = "✔" if os.path.exists(path) else "✘"
        print(f"     {mark} {label:<16} {path}")

    tools = [
        ("NetMHCpan", NETMHCPAN_BIN),
        ("NetMHCIIpan", NETMHCIIPAN_BIN),
        ("GibbsCluster", GIBBSCLUSTER_SCRIPT),
        ("AlgPred2", ALGPRED_SCRIPT),
        ("ToxinPred2", TOXINPRED_SCRIPT),
        ("IL2Pred", IL2PRED_SCRIPT),
        ("IL4Pred2", IL4PRED_SCRIPT),
        ("IFNEpitope2", IFNEPITOPE_SCRIPT),
        ("Vaxign-ML", VAXIGN_SCRIPT),
    ]
    missing = [label for label, path in tools if not Path(path).exists()]
    print("   Tools:")
    for label, path in tools:
        mark = "✔" if Path(path).exists() else "○"
        print(f"     {mark} {label:<16} {path}")
    if missing:
        print(f"⚠️ {len(missing)} tool(s) unavailable: {', '.join(missing)}")
        print("   -> Run ./veda-doctor for details and how to install them")

    if not os.path.exists(BLASTP_BIN):
        print(f"⚠️ WARNING: blastp not found at {BLASTP_BIN}")
        print("   -> AlgPred2/ToxinPred2/IFNEpitope2 hybrid modes need it")

#: Guards the read-modify-write in every function below that touches
#: project_data.json, against other threads of this process. They no longer
#: run one at a time: a launch is recorded on the request thread while a
#: previous step's completion is recorded on its job thread, and two steps of
#: one project can finish together. Without this, two read-modify-writes
#: interleave and the later write drops the earlier one's entry -- a step's
#: provenance silently disappearing.
_METADATA_LOCK = threading.RLock()

#: Name of the advisory lock that extends that guarantee across processes.
#: Deliberately not projects.LOCK_FILENAME, which is the user-facing "someone
#: else has this project open" lock and means something else entirely.
METADATA_LOCK_FILENAME = ".project_data.lock"

#: Nesting depth of the guard below, read and written only while
#: _METADATA_LOCK is held, so it needs no protection of its own. Without it a
#: nested call would wait on an flock its own thread already owns on a
#: different descriptor, which is a deadlock rather than a reentry.
_guard_depth = 0

#: Said once, not per write, if the project folder cannot do advisory locks.
_guard_warned = False

# tempfile.mkstemp creates at 0600, and os.replace carries the temp's mode
# onto the target -- so writing through a temp silently tightens a
# project_data.json that the plain open() it replaced had created at 0664.
# On a shared drive, where a second machine opening the same project is a case
# the session lock exists to handle, that locks the other account out of the
# provenance of its own runs, on the next step launch, with nothing said.
# Read the umask once here rather than per write: it is a get-and-restore
# pair, and doing that repeatedly from a writer thread is a race for no gain.
_umask = os.umask(0)
os.umask(_umask)

#: Mode for a project_data.json that does not exist yet -- what the plain
#: `open(path, "w")` this replaced would have given it. An existing file keeps
#: whatever mode it already has; see _write_metadata.
_NEW_METADATA_MODE = 0o666 & ~_umask
del _umask


@contextlib.contextmanager
def _metadata_guard(meta_file: Path):
    """Exclusive for the whole read-modify-write: threads, then processes.

    The thread lock alone is not enough. During cutover the plan is for the
    Streamlit app and the new server to run against the same projects (§19),
    which is two processes writing one project_data.json, and the measured
    result without this is most entries lost -- 176 of 240 across four
    writers. flock makes the sequence atomic for anyone who also takes it.

    A project folder can be a bind mount or a FUSE mount, and advisory locks
    are not guaranteed on either. If the lock cannot be taken, carry on with
    the thread lock only: that is exactly today's behaviour, so a filesystem
    that cannot lock is no worse off than before, and the atomic rename still
    rules out a torn read.
    """
    global _guard_depth, _guard_warned
    with _METADATA_LOCK:
        if _guard_depth:
            _guard_depth += 1
            try:
                yield
            finally:
                _guard_depth -= 1
            return

        fd = None
        if fcntl is not None:
            try:
                meta_file.parent.mkdir(parents=True, exist_ok=True)
                fd = os.open(meta_file.parent / METADATA_LOCK_FILENAME,
                             os.O_RDWR | os.O_CREAT, 0o644)
                fcntl.flock(fd, fcntl.LOCK_EX)
            except OSError as exc:
                if fd is not None:
                    with contextlib.suppress(OSError):
                        os.close(fd)
                    fd = None
                if not _guard_warned:
                    _guard_warned = True
                    print("NOTE: this project folder does not support advisory"
                          f" locks ({exc}); provenance is still written"
                          " atomically, but two processes writing at once can"
                          " lose an entry.")
        _guard_depth = 1
        try:
            yield
        finally:
            _guard_depth = 0
            if fd is not None:
                with contextlib.suppress(OSError):
                    fcntl.flock(fd, fcntl.LOCK_UN)
                with contextlib.suppress(OSError):
                    os.close(fd)


def _sweep_stale_temps(directory: Path, older_than=60.0):
    """Remove write temps orphaned by a crash.

    A process killed between mkstemp and os.replace leaves its temp behind;
    25 SIGKILLs mid-write left 24 of them. Only ones older than a minute, so
    this cannot touch a write in flight on a filesystem where the guard above
    had to fall back to the thread lock.
    """
    now = time.time()
    for stale in directory.glob(".project_data_*"):
        try:
            if now - stale.stat().st_mtime > older_than:
                stale.unlink()
        except OSError:
            pass          # someone else got there first, or cannot be removed


def _read_metadata(meta_file: Path) -> dict:
    if meta_file.exists():
        try:
            with open(meta_file, 'r') as f:
                return json.load(f)
        except Exception:
            pass  # Start fresh if file is corrupt or empty
    return {}


def _write_metadata(meta_file: Path, data: dict):
    """Written to a temp file and renamed into place.

    `open(path, "w")` truncates before it writes, so a reader arriving in
    that window sees an empty file -- and _read_metadata treats empty as
    corrupt and starts fresh, which turns a torn read into every step's
    record vanishing. os.replace is atomic, so a reader sees either the
    whole old file or the whole new one. Same idiom, for the same reason,
    as the registry write in projects.py.
    """
    meta_file.parent.mkdir(parents=True, exist_ok=True)
    _sweep_stale_temps(meta_file.parent)
    try:
        mode = meta_file.stat().st_mode & 0o777
    except OSError:
        mode = _NEW_METADATA_MODE
    fd, tmp = tempfile.mkstemp(dir=str(meta_file.parent),
                               prefix=".project_data_")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=4)
            f.flush()
            os.fsync(f.fileno())
            os.fchmod(f.fileno(), mode)
        os.replace(tmp, meta_file)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _jsonable(value):
    """Paths and sets are common in the parameters a worker is launched with."""
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, (set, frozenset)):
        return sorted(str(v) for v in value)
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def record_run_start(project_dir: Path, step_name: str, inputs: dict,
                     parameters: dict = None):
    """Provenance, written at the moment a run is launched.

    This exists because the metadata used to be written from the code that
    *renders* a finished step, which runs on every page draw. The values it
    had to hand were the widget's current ones, not the ones the run had
    actually used, so merely opening a step's page rewrote its record: the
    timestamp became "last viewed", a GibbsCluster run on peptide.fasta was
    recorded as running on whatever the selectbox now defaulted to, and a
    NetMHCpan run over 2,915 alleles was recorded as using none, because the
    multiselect is empty on a freshly loaded page.

    Written here, the inputs and parameters are the ones being handed to the
    worker, and nothing that happens afterwards can overwrite them except
    another run.
    """
    meta_file = project_dir / PROJECT_METADATA_FILENAME
    with _metadata_guard(meta_file):
        data = _read_metadata(meta_file)
        now = datetime.now().isoformat()
        data[step_name] = {
            "timestamp": now,
            "started": now,
            "state": "running",
            "inputs": _jsonable(inputs or {}),
            "outputs": {},
            "parameters": _jsonable(parameters or {}),
        }
        _write_metadata(meta_file, data)


def record_run_finish(project_dir: Path, step_name: str, outputs: dict,
                      parameters: dict = None):
    """Fill in what is only knowable once the run is over.

    Safe to call from render code, which is where completion is noticed:
    it never touches `inputs` or the parameters recorded at launch, and it
    returns without writing once the step is already marked finished. So a
    page can be redrawn any number of times without the record moving.

    `parameters` here is for values derived from the *results* (elapsed
    time, how many rows came back) -- not for widget state.
    """
    meta_file = project_dir / PROJECT_METADATA_FILENAME
    with _metadata_guard(meta_file):
        data = _read_metadata(meta_file)
        entry = data.get(step_name)

        if entry is not None and entry.get("state") == "completed":
            return  # Already recorded; a redraw must not move the record.

        now = datetime.now().isoformat()
        if entry is None:
            # No launch record: a run from before this was tracked, or one
            # started by another process. Keep what can be known truthfully
            # and say nothing about inputs rather than inventing them.
            entry = {"timestamp": now, "started": None,
                     "inputs": {}, "parameters": {}}
        entry["state"] = "completed"
        entry["finished"] = now
        entry["timestamp"] = now
        entry["outputs"] = _jsonable(outputs or {})
        if parameters:
            entry.setdefault("parameters", {})
            entry["parameters"].update(_jsonable(parameters))
        data[step_name] = entry
        _write_metadata(meta_file, data)


def update_project_metadata(project_dir: Path, step_name: str, inputs: dict, outputs: dict, parameters: dict = None):
    """
    Updates the project JSON file with step execution details (time, inputs, outputs, parameters).
    """
    meta_file = project_dir / PROJECT_METADATA_FILENAME
    with _metadata_guard(meta_file):
        data = _read_metadata(meta_file)
        data[step_name] = {
            "timestamp": datetime.now().isoformat(),
            "inputs": inputs,
            "outputs": outputs,
            "parameters": parameters or {}
        }
        _write_metadata(meta_file, data)

if __name__ == "__main__":
    check_paths()
