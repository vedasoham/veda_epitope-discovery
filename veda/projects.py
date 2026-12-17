"""Projects: a named analysis, a directory the user chose, and a registry.

The app used to work on one flat `data/` directory inside its own install, so
a second analysis overwrote the first and results lived wherever the software
happened to be unpacked. A *project* is now a name plus a directory the user
picks -- on another disk, an external drive, a share -- and everything that
step writes or the user saves goes there.

The registry is a hidden JSON file in the app directory. It holds, for every
project, its name, directory, creation and modification times, how far it has
got and whether it is finished, plus counters since installation. It is
re-read and brought up to date every time the home page is drawn, so it never
drifts from what is actually on disk.

Two things are deliberately *not* trusted to it:

*Progress* is recomputed from the directory, never read back as fact. The
registry caches a stage so the home page can list twenty projects without
stat-ing twenty trees, but opening one always re-derives it. A cached number
can go stale -- a file deleted outside the app, a tool re-run from a shell --
and the registry would then be confidently wrong about work that exists.

*The directory* is checked before use. Research data gets moved, and the
honest response to "the files are not where this project says" is to ask,
not to silently recreate an empty tree and report no results.
"""

import copy
import json
import math
import os
import re
import shutil
import socket
import tempfile
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

from veda import results as tool_results
from veda.services import fsinfo

#: The registry, hidden, in the app directory. Named with a leading dot so it
#: does not clutter a listing of the install.
STATE_FILENAME = ".veda_projects.json"

#: Written inside a project while it is open, so a second tab or a second
#: machine on a shared drive is noticed rather than quietly interleaving
#: writes into the same results.
LOCK_FILENAME = ".veda_lock.json"

#: The advisory lock that serialises provenance writes, which is a different
#: lock for a different purpose -- see config._metadata_guard. The name is
#: repeated rather than imported because this module imports no config (it is
#: what config-free project handling looks like); test_metadata_writes.py
#: asserts the two spellings stay in step.
METADATA_LOCK_FILENAME = ".project_data.lock"

#: A lock whose heartbeat is older than this is treated as abandoned -- the
#: browser tab was closed, or the server was killed, neither of which gets a
#: chance to clean up.
LOCK_STALE_SECONDS = 180

SCHEMA_VERSION = 1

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

PIPELINE_STEPS = [s for s in STEP_LABELS
                  if s.split(".", 1)[0].isdigit() and int(s.split(".", 1)[0]) <= 12]

#: Any of these means step 1 produced something. Step 1's output is an input
#: to everything downstream rather than a tool result, so it is not in the
#: `backend.results` registry and has to be named here.
STEP1_MARKERS = (
    "peptide.fasta",
    "master_proteins.fasta",
    "inputs/SB_peptides.fasta",
    "inputs/WB_peptides.fasta",
    "inputs/NB_peptides.fasta",
    "inputs/deeploc_filtered_proteins.fasta",
)

#: Where a project keeps things the app saves on the user's behalf, as opposed
#: to tool output. Figures and collected tables land here.
FIGURES_SUBDIR = "figures"
RESULTS_SUBDIR = "results"

#: Written into a project folder that VEDA made itself, naming the project it
#: was made for and when.
#:
#: It is not decoration. `looks_like_project` is the guard on deleting a
#: folder, and it answers by looking for pipeline output -- so a project
#: created and then abandoned before anything ran had no output, did not look
#: like a project, and could not be deleted with its folder. That was
#: defensible while the *user* chose the folder: refusing to delete a
#: directory VEDA did not create is the right instinct. It stops being
#: defensible now that VEDA chooses the folder, because the answer became
#: "delete it yourself" about a path the user never typed.
STAMP_FILENAME = ".veda_project.json"

_SLUG_STRIP = re.compile(r"[^a-z0-9]+")


def _now():
    return datetime.now().replace(microsecond=0).isoformat()


def slugify(label, fallback="project"):
    """A registry id that still reads like what the user typed.

    Accented letters fold to their base ("Café" -> "cafe"). A letter with no
    ASCII form at all, such as a Greek one, is dropped rather than
    transliterated, because there is no honest single-letter rendering of it.
    Separator runs collapse, so dropping a character never leaves a double
    hyphen, and a label that reduces to nothing falls back rather than
    producing an empty id.
    """
    text = unicodedata.normalize("NFKD", str(label or ""))
    text = text.encode("ascii", "ignore").decode("ascii").lower()
    text = _SLUG_STRIP.sub("-", text).strip("-")
    return text[:60] or fallback


# --- progress, read from the directory --------------------------------------

def step1_done(directory):
    directory = Path(directory)
    for rel in STEP1_MARKERS:
        try:
            p = directory / rel
            if p.is_file() and p.stat().st_size > 0:
                return True
        except OSError:
            continue
    meta = read_metadata(directory)
    return bool(meta.get("upload_and_filter") or meta.get("fetch_sequences"))


def read_metadata(directory):
    """`project_data.json` from a project directory, or {}."""
    p = Path(directory) / "project_data.json"
    if not p.exists():
        return {}
    try:
        with open(p) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _scan_done_steps(directory):
    """The set of pipeline steps whose output is on disk right now."""
    directory = Path(directory)
    done = set()
    if not directory.is_dir():
        return done
    if step1_done(directory):
        done.add("1. Upload & Filter")
    for label, key in STEP_TOOL_KEY.items():
        tool = tool_results.BY_KEY.get(key)
        if tool is None:
            continue
        try:
            if tool.locate(directory) is not None:
                done.add(label)
        except OSError:
            continue
    return done


def done_steps(directory):
    """The set of pipeline steps whose output is on disk right now.

    Cached briefly. The scan is a dozen globs over the project folder, which
    costs nothing locally and about a second and a half on a mounted share
    -- and the sidebar asks for it on every redraw, so it was most of the
    delay between clicking something and seeing it happen. `forget()` below
    clears it when this app is the one that changed the folder.
    """
    return fsinfo.cached(("done_steps", str(directory)),
                         lambda: _scan_done_steps(directory))


def forget(directory=None):
    """Drop what was remembered about a project folder's contents.

    Called when a run starts or ends: the step list and the file listing are
    exactly what has just changed, and waiting out the cache would show the
    old answer for a few seconds.
    """
    fsinfo.invalidate()


def next_step(done):
    for label in PIPELINE_STEPS:
        if label not in done:
            return label
    return "13. Results"


def scan(directory):
    """How far a directory has got: {done, total, next, has_results}."""
    done = done_steps(directory)
    return {
        "done": len(done),
        "total": len(PIPELINE_STEPS),
        "next": next_step(done),
        "has_results": bool(done - {"1. Upload & Filter"}),
        "steps": sorted(done, key=PIPELINE_STEPS.index),
    }


# --- the registry -----------------------------------------------------------

def veda_home():
    """`$VEDA_HOME`, or `~/.veda`: where this machine's VEDA state lives."""
    return Path(os.environ.get("VEDA_HOME") or (Path.home() / ".veda"))


def state_path(app_dir=None):
    """Where the registry lives.

    `$VEDA_HOME/.veda_projects.json`, which is `~/.veda/` unless told
    otherwise -- the same place the installer already writes
    `veda_paths.json`, the mamba environments and the tool paths.

    WHY NOT BESIDE THE CODE, WHICH IS WHERE IT USED TO GO
    -----------------------------------------------------
    This used to default to `config.PROJECT_ROOT`, falling back to the home
    directory only when the tree was not writable. For a single checkout
    that works, and it is how the project list on this machine came to live
    inside a source tree. Three things make it wrong:

      * It is per-machine user state sitting in a source tree. A reinstall
        by re-clone, or a `git clean -xdf`, loses the list of every project
        the user has ever opened.
      * One machine with two checkouts has two lists. This machine has
        three checkouts of VEDA, and the rebuild reading its own tree would
        have opened with an empty project list while the user's projects sat
        in the other tree's file -- a cutover that loses your work without
        an error message.
      * An install under a system prefix is read-only, so the fallback fires
        and the location depends on where the app happens to be installed.

    `app_dir`, when given, still wins: the tests pass their own, and the one
    thing worse than the wrong default is a test suite that overwrites the
    user's real project list.

    If `$VEDA_HOME` cannot be created -- a read-only home, a container with
    no writable mount -- this falls back to the home directory itself rather
    than raising, because losing the list is worse than putting it somewhere
    untidy.
    """
    if app_dir is not None:
        app_dir = Path(app_dir)
        if os.access(app_dir, os.W_OK):
            return app_dir / STATE_FILENAME

    home = veda_home()
    try:
        home.mkdir(parents=True, exist_ok=True)
    except OSError:
        return Path.home() / STATE_FILENAME
    return home / STATE_FILENAME


def blank_state():
    return {
        "version": SCHEMA_VERSION,
        "installed_at": _now(),
        "counters": {"created": 0, "finished": 0},
        "last_active": None,
        "projects": [],
    }


def load_state(app_dir=None):
    """The registry, repaired if need be.

    A corrupt registry is kept aside rather than deleted: it is the only
    record of where a user's projects are, and a half-written file can often
    still be read by eye.
    """
    path = state_path(app_dir)
    if not path.exists():
        adopted = _adopt_tree_local(path, app_dir)
        if adopted is None:
            return blank_state()
        path = adopted
    try:
        with open(path) as f:
            data = json.load(f)
    except Exception:
        try:
            path.replace(path.with_suffix(path.suffix + ".corrupt"))
        except OSError:
            pass
        return blank_state()
    if not isinstance(data, dict) or not isinstance(data.get("projects"), list):
        return blank_state()
    base = blank_state()
    base.update({k: v for k, v in data.items() if k in base})
    base["counters"] = {**blank_state()["counters"],
                        **(data.get("counters") or {})}
    return base


def _adopt_tree_local(path, app_dir):
    """Carry a registry left in the source tree over to `$VEDA_HOME`, once.

    `state_path` used to default to the source tree, so an install that
    predates that change has its project list beside the code. Starting with
    a blank one would read as "all my projects are gone", so the old file is
    copied across on first read -- copied, not moved, so that the old
    location keeps working for anything still reading it.

    Only when the caller did not name an `app_dir`: a test that passes one
    is asking about a specific file and must not be handed somebody else's.
    """
    if app_dir is not None:
        return None
    from veda.config import PROJECT_ROOT
    legacy = Path(PROJECT_ROOT) / STATE_FILENAME
    if not legacy.is_file() or legacy == path:
        return None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(legacy, path)
    except OSError:
        # Nothing to repair: read it where it is and leave the move to
        # somebody who can write.
        return legacy
    return path


def save_state(state, app_dir=None):
    """Write the registry atomically.

    Streamlit reruns the script constantly and a run can be interrupted at
    any moment, so the file is written whole and renamed into place. A
    truncated registry would lose every project's location.
    """
    path = state_path(app_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".veda_state_")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(state, f, indent=2, sort_keys=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path


def refresh(state, app_dir=None, save=True):
    """Bring every project's cached stage back in line with its directory.

    Called whenever the home page is drawn. Projects are listed there with a
    progress bar, and a bar that disagrees with the directory is worse than
    no bar at all.
    """
    changed = False
    for rec in state.get("projects", []):
        directory = Path(rec.get("directory", ""))
        present = directory.is_dir()
        info = scan(directory) if present else {
            "done": 0, "total": len(PIPELINE_STEPS),
            "next": PIPELINE_STEPS[0], "has_results": False, "steps": []}

        stage = {k: info[k] for k in ("done", "total", "next", "has_results")}
        if rec.get("stage") != stage or rec.get("missing") != (not present):
            rec["stage"] = stage
            rec["missing"] = not present
            rec["modified"] = _now()
            changed = True

        # Auto-finish on a full twelve. A project marked done by hand keeps
        # that status even if a later step adds output.
        if info["done"] >= len(PIPELINE_STEPS) and rec.get("status") == "ongoing":
            rec["status"] = "finished"
            rec["finished_at"] = _now()
            rec["finished_by"] = "auto"
            state.setdefault("counters", {})["finished"] = \
                int(state["counters"].get("finished", 0)) + 1
            changed = True

    if changed and save:
        try:
            save_state(state, app_dir)
        except OSError:
            pass
    return state


def get(state, project_id):
    for rec in state.get("projects", []):
        if rec.get("id") == project_id:
            return rec
    return None


def _unique_id(state, base):
    taken = {r.get("id") for r in state.get("projects", [])}
    if base not in taken:
        return base
    n = 2
    while f"{base}-{n}" in taken:
        n += 1
    return f"{base}-{n}"


class ProjectError(Exception):
    """Something the user needs to fix, phrased for them."""


def validate_directory(directory, expect_existing=False):
    """Check a path can hold a project, and say why not in the user's terms.

    Returns the resolved Path. Raises ProjectError with a message meant to be
    shown as-is.
    """
    raw = str(directory or "").strip()
    if not raw:
        raise ProjectError("Give a folder for the project's data.")

    # What a file manager shows in its address bar is a URI, and that is what
    # gets copied. It cannot be opened -- every tool this app runs is a
    # separate process that takes a filename -- but when the server is
    # already mounted, the same folder does have a real path.
    _m = _URI.match(raw)
    _scheme = _m.group("scheme").lower() if _m else ""
    if _scheme in MOUNTABLE_SCHEMES:
        mounted = resolve_uri(raw)
        if mounted is None:
            raise ProjectError(
                f"“{raw}” is a {_scheme.upper()} address, not a folder this "
                f"machine can open, and {_scheme.upper()} is not mounted from "
                "that server right now. Mount it first -- Connect to Server "
                "in your file manager, or `sshfs user@host:/remote/path "
                "/some/local/folder` in a terminal -- then choose the folder "
                "it appears at. Mounted, it is an ordinary path and "
                "everything here works on it.")
        path = mounted
    else:
        path = Path(raw).expanduser()

    if not path.is_absolute():
        raise ProjectError(
            f"Use a full path starting with /, not “{raw}”. "
            "A relative path would land wherever the app happens to run from.")
    if path.exists() and not path.is_dir():
        raise ProjectError(f"{path} is a file, not a folder.")
    if expect_existing:
        if not path.is_dir():
            raise ProjectError(f"{path} does not exist.")
        return path.resolve()

    probe = path if path.exists() else path.parent
    if not probe.exists():
        raise ProjectError(
            f"{probe} does not exist, so {path.name} cannot be created inside "
            "it. Create the parent folder first, or pick another location.")
    if not os.access(probe, os.W_OK):
        raise ProjectError(f"No permission to write inside {probe}.")
    return path.resolve()


#: A failed search for a free folder name stops here rather than spinning.
#: Reaching it means five hundred folders named after the same project, which
#: is a fault to report, not a counter to keep incrementing.
_MAX_SUFFIX = 500


def default_project_dir(state, name, root):
    """Where VEDA will put a project called `name`: `<root>/<slug>`.

    Pure, and deliberately so -- the page that previews the path calls this
    on every keystroke, and a function that made a directory would leave a
    trail of empty folders named after everything the user half-typed.
    `create` makes the folder.

    A name whose slug is taken gets `-2`, `-3`, and so on. Two things count
    as taken: a folder another project already uses, and a folder that
    exists with anything in it. An existing *empty* folder is reused, which
    is what makes a cancelled create leave nothing behind to work around.
    """
    root = Path(root).expanduser()
    taken = set()
    for rec in state.get("projects", []):
        raw = str(rec.get("directory") or "").strip()
        if not raw:
            continue
        here = Path(raw).expanduser()
        taken.add(str(here))
        try:
            taken.add(str(here.resolve()))
        except OSError:
            pass

    def free(candidate):
        if str(candidate) in taken:
            return False
        try:
            if str(candidate.resolve()) in taken:
                return False
        except OSError:
            pass
        try:
            return not any(candidate.iterdir())
        except FileNotFoundError:
            return True          # nothing there: ours to make
        except NotADirectoryError:
            return False         # a file of that name is in the way
        except OSError:
            return False         # unreadable: do not assume it is free

    base = slugify(name)
    if free(root / base):
        return root / base
    for n in range(2, _MAX_SUFFIX + 1):
        candidate = root / f"{base}-{n}"
        if free(candidate):
            return candidate
    raise ProjectError(
        f"{root} already holds {_MAX_SUFFIX} folders named after “{name}”. "
        "Give this project a different name, or tidy that folder up.")


def write_stamp(directory, rec):
    """Leave a note in a folder VEDA made, saying which project it is for.

    Best-effort on purpose. The stamp is what lets `looks_like_project` --
    and so deleting a project with its files -- recognise a folder VEDA
    created and nothing has run in yet. Failing to write it costs that
    recognition and nothing else, so it must not cost the user their
    project.
    """
    payload = {"veda_project": True,
               "id": rec.get("id"),
               "name": rec.get("name"),
               "created": rec.get("created")}
    try:
        (Path(directory) / STAMP_FILENAME).write_text(
            json.dumps(payload, indent=2) + "\n")
        return True
    except OSError:
        return False


def create(state, name, directory=None, app_dir=None, root=None):
    """Register a new project and make its directory.

    With no `directory`, VEDA chooses one: `<root>/<slug>`, made along with
    the two folders the app writes into. That is the ordinary path now --
    the user gives a name and nothing else. `root` comes from
    `config.projects_root()`; it is passed in rather than imported because
    this module reads no config, and because a test must be able to say
    where its projects go.

    A directory that already holds pipeline output is accepted rather than
    refused -- that is how an analysis run before this version, or copied
    from a colleague, gets adopted -- but it is reported back so the caller
    can say so.
    """
    name = str(name or "").strip()
    if not name:
        raise ProjectError("Give the project a name.")

    chosen = str(directory or "").strip()
    ours = not chosen
    if ours:
        if root is None:
            raise ProjectError("Give a folder for the project's data.")
        target = default_project_dir(state, name, root)
        # VEDA owns this path, so it makes the whole chain. A path the *user*
        # typed gets one level only -- see `validate_directory` -- because a
        # typo in a long path should not quietly build a tree of empty
        # folders somewhere nobody will look.
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ProjectError(
                f"Could not make {target.parent}, where VEDA keeps the "
                f"projects it creates: {exc.strerror or exc}. Set "
                "$VEDA_DATA_DIR to a folder you can write to, or choose a "
                "folder for this project yourself.")
        chosen = str(target)

    path = validate_directory(chosen)
    for rec in state.get("projects", []):
        if Path(rec.get("directory", "")) == path:
            raise ProjectError(
                f"“{rec.get('name')}” already uses {path}. "
                "Two projects writing to one folder would overwrite each "
                "other's results.")
    path.mkdir(parents=True, exist_ok=True)

    info = scan(path)
    rec = {
        "id": _unique_id(state, slugify(name)),
        "name": name,
        "directory": str(path),
        "created": _now(),
        "modified": _now(),
        "last_opened": None,
        "status": "ongoing",
        "finished_at": None,
        "finished_by": None,
        "missing": False,
        "stage": {k: info[k] for k in ("done", "total", "next", "has_results")},
        "note": "",
    }
    if ours:
        # In a folder VEDA made, lay it out: the two directories the app
        # itself writes into, and a note saying which project this is.
        #
        # ONLY in a folder VEDA made. A folder the user chose is theirs --
        # it may be an existing analysis being adopted, or a directory with
        # other things in it -- and adding directories to it uninvited is
        # how the folder they pointed at stops looking like the folder they
        # pointed at. `tests/test_api_figures.py` holds the other end of
        # this: a refused upload must not leave a `figures/` behind.
        for sub in (RESULTS_SUBDIR, FIGURES_SUBDIR):
            try:
                (path / sub).mkdir(exist_ok=True)
            except OSError:
                pass
        write_stamp(path, rec)
    state.setdefault("projects", []).insert(0, rec)
    state.setdefault("counters", {})["created"] = \
        int(state["counters"].get("created", 0)) + 1
    save_state(state, app_dir)
    return rec, info["done"] > 0


def relocate(state, project_id, directory, app_dir=None):
    """Point a project at where its data actually is now."""
    rec = get(state, project_id)
    if rec is None:
        raise ProjectError("That project is no longer in the list.")
    path = validate_directory(directory, expect_existing=True)
    for other in state.get("projects", []):
        if other is not rec and Path(other.get("directory", "")) == path:
            raise ProjectError(
                f"“{other.get('name')}” already uses {path}.")
    rec["directory"] = str(path)
    rec["missing"] = False
    rec["modified"] = _now()
    info = scan(path)
    rec["stage"] = {k: info[k] for k in ("done", "total", "next", "has_results")}
    save_state(state, app_dir)
    return rec, info


def rename(state, project_id, new_name, app_dir=None):
    rec = get(state, project_id)
    if rec is None:
        raise ProjectError("That project is no longer in the list.")
    new_name = str(new_name or "").strip()
    if not new_name:
        raise ProjectError("Give the project a name.")
    rec["name"] = new_name
    rec["modified"] = _now()
    save_state(state, app_dir)
    return rec


def duplicate(state, project_id, new_name, directory=None, copy_data=False,
              app_dir=None, root=None):
    """Copy a project's setup, and optionally its data.

    Settings only by default. A finished project's directory can be tens of
    gigabytes, and the usual reason to duplicate one is to re-run the same
    input with different parameters -- for which the old tool output is not
    wanted and would be read as already-done progress.
    """
    src = get(state, project_id)
    if src is None:
        raise ProjectError("That project is no longer in the list.")
    src_dir = Path(src.get("directory", ""))
    if not src_dir.is_dir():
        raise ProjectError(
            f"{src_dir} is not there, so it cannot be copied. "
            "Point the project at its data first.")

    rec, _ = create(state, new_name, directory, app_dir=app_dir, root=root)
    dest = Path(rec["directory"])
    try:
        if copy_data:
            for item in src_dir.iterdir():
                # The stamp is skipped along with the locks, and for a
                # sharper reason than they are: copied, it would leave the
                # new folder holding a note naming the *old* project.
                if item.name in (LOCK_FILENAME, METADATA_LOCK_FILENAME,
                                 STAMP_FILENAME):
                    continue
                target = dest / item.name
                if item.is_dir():
                    shutil.copytree(item, target, dirs_exist_ok=True)
                else:
                    shutil.copy2(item, target)
        else:
            for item in ("project_config.json",):
                if (src_dir / item).exists():
                    shutil.copy2(src_dir / item, dest / item)
    except OSError as exc:
        raise ProjectError(f"Copy failed: {exc}")

    rec["note"] = f"Duplicated from “{src.get('name')}”."
    info = scan(dest)
    rec["stage"] = {k: info[k] for k in ("done", "total", "next", "has_results")}
    save_state(state, app_dir)
    return rec


def set_note(state, project_id, note, app_dir=None):
    """Store the project's note -- what it is, which antigen, which question.

    A name is not enough six months later. Kept in the registry rather than a
    file in the project folder so it survives the folder being moved, and so
    the home page can show it without opening every directory.
    """
    rec = get(state, project_id)
    if rec is None:
        raise ProjectError("That project is no longer in the list.")
    rec["note"] = str(note or "").strip()[:2000]
    rec["modified"] = _now()
    save_state(state, app_dir)
    return rec


#: What goes into a "results only" export. The raw tool output under a
#: finished project can be tens of gigabytes -- NetMHCpan's .txt alone was
#: 247,775 rows -- and none of it is what a collaborator asked for.
EXPORT_KEEP_DIRS = (RESULTS_SUBDIR, FIGURES_SUBDIR)
EXPORT_KEEP_FILES = ("project_config.json", "metadata.json")
EXPORT_KEEP_SUFFIXES = (".csv", ".tsv", ".xlsx", ".fasta", ".faa", ".json",
                        ".png", ".svg", ".pdf", ".html", ".md", ".txt")

#: Never exported, whatever the mode: the lock and the stamp are about this
#: machine -- the stamp names an id in *this* registry -- and the caches are
#: rebuildable and large.
EXPORT_SKIP = {LOCK_FILENAME, METADATA_LOCK_FILENAME, STAMP_FILENAME,
               "__pycache__", ".git", ".ipynb_checkpoints"}

#: Nor these, by suffix. The result viewer's SQLite index sits beside the
#: JSON it was built from -- `netmhcpan/netmhc_results.sqlite` -- and it is
#: 17.6 MB for a 143,782-record run, rebuilt in under half a second from a
#: file that is in the export anyway. Part II §27.3 asks for this by name,
#: for the "all" mode: "results" already drops it by suffix, but an "all"
#: export of a finished project would otherwise carry every index and the
#: half-written `.sqlite.building` scratch file of any that was interrupted.
EXPORT_SKIP_SUFFIXES = (".sqlite", ".sqlite3", ".sqlite.building", ".db")


def export_contents(directory, mode="results"):
    """[(path_on_disk, name_in_zip)] and the total bytes they come to.

    Listed before anything is written so the caller can show the size and the
    file count first: a 40 GB "all" export of a finished project should be a
    decision, not a surprise.
    """
    root = Path(directory)
    if not root.is_dir():
        raise ProjectError(f"{root} is not there, so there is nothing to export.")
    items, total = [], 0
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        rel = path.relative_to(root)
        if any(part in EXPORT_SKIP for part in rel.parts):
            continue
        if rel.name.endswith(EXPORT_SKIP_SUFFIXES):
            continue
        if mode == "results":
            top = rel.parts[0]
            keep = (top in EXPORT_KEEP_DIRS
                    or (len(rel.parts) == 1
                        and (rel.name in EXPORT_KEEP_FILES
                             or path.suffix.lower() in EXPORT_KEEP_SUFFIXES)))
            if not keep:
                continue
        try:
            total += path.stat().st_size
        except OSError:
            continue
        items.append((path, rel))
    return items, total


def export_zip(state, project_id, dest_dir, mode="results", app_dir=None):
    """Write the project to a .zip next to wherever the user asked.

    Written to a file rather than held in memory for a download button: a
    results export of a complete run is in the hundreds of megabytes and an
    "everything" export is in the tens of gigabytes, and Streamlit's download
    button keeps the whole payload in the server's RAM and then in the
    browser's. The path is reported instead, which also means the zip is
    still there after the tab is closed.
    """
    import zipfile

    rec = get(state, project_id)
    if rec is None:
        raise ProjectError("That project is no longer in the list.")
    src = Path(rec.get("directory", ""))
    items, total = export_contents(src, mode)
    if not items:
        raise ProjectError(
            "Nothing to export yet -- that project has no results or figures "
            "in it." if mode == "results" else f"{src} is empty.")

    dest_dir = validate_directory(dest_dir or src.parent)
    dest_dir.mkdir(parents=True, exist_ok=True)
    space = free_space(dest_dir)
    if space and space[0] < total * 1.1:
        raise ProjectError(
            f"The export is about {human_bytes(total)} and only "
            f"{human_bytes(space[0])} is free at {dest_dir}. "
            "Pick somewhere with more room.")

    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    out = dest_dir / f"{slugify(rec.get('name', 'project'))}-{mode}-{stamp}.zip"
    root_name = slugify(rec.get("name", "project"))
    tmp = out.with_suffix(".zip.part")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED,
                             compresslevel=6, allowZip64=True) as zf:
            manifest = {
                "project": rec.get("name"),
                "exported": _now(),
                "mode": mode,
                "source_directory": str(src),
                "steps_done": (rec.get("stage") or {}).get("done"),
                "note": rec.get("note", ""),
                "files": len(items),
            }
            zf.writestr(f"{root_name}/veda-export.json",
                        json.dumps(manifest, indent=2))
            for path, rel in items:
                zf.write(path, f"{root_name}/{rel.as_posix()}")
        os.replace(tmp, out)
    except OSError as exc:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise ProjectError(f"Export failed: {exc}")
    return out, len(items), total


def search(records, query):
    """Filter a project list by name, folder or note.

    Matches every whitespace-separated word, in any order and anywhere in
    those three fields, so "tau drive2" finds the tau project on the second
    drive without the user remembering which came first in the name.
    """
    words = [w for w in str(query or "").lower().split() if w]
    if not words:
        return list(records)
    out = []
    for rec in records:
        hay = " ".join(str(rec.get(k, "") or "").lower()
                       for k in ("name", "directory", "note", "id"))
        if all(w in hay for w in words):
            out.append(rec)
    return out


def archive(state, project_id, archived=True, app_dir=None):
    rec = get(state, project_id)
    if rec is None:
        raise ProjectError("That project is no longer in the list.")
    if archived:
        rec["status_before_archive"] = rec.get("status", "ongoing")
        rec["status"] = "archived"
    else:
        rec["status"] = rec.pop("status_before_archive", "ongoing")
    rec["modified"] = _now()
    save_state(state, app_dir)
    return rec


def mark_finished(state, project_id, finished=True, app_dir=None):
    """Mark a project done by hand, without all twelve steps.

    Needed because skipping tools is normal: a run that only ever wanted MHC
    binding predictions is finished at four of twelve, and would otherwise
    sit in the ongoing list forever.
    """
    rec = get(state, project_id)
    if rec is None:
        raise ProjectError("That project is no longer in the list.")
    was = rec.get("status")
    if finished:
        rec["status"] = "finished"
        rec["finished_at"] = _now()
        rec["finished_by"] = "user"
        if was != "finished":
            state.setdefault("counters", {})["finished"] = \
                int(state["counters"].get("finished", 0)) + 1
    else:
        rec["status"] = "ongoing"
        rec["finished_at"] = None
        rec["finished_by"] = None
        if was == "finished":
            state["counters"]["finished"] = max(
                0, int(state["counters"].get("finished", 0)) - 1)
    rec["modified"] = _now()
    save_state(state, app_dir)
    return rec


def remove(state, project_id, delete_files=False, app_dir=None):
    """Drop a project from the list, and optionally delete its data.

    Deleting is refused unless the directory still looks like a VEDA project.
    A mistyped or relocated path could otherwise point at a home directory,
    and this would delete it.
    """
    rec = get(state, project_id)
    if rec is None:
        raise ProjectError("That project is no longer in the list.")
    directory = Path(rec.get("directory", ""))
    removed_files = False
    if delete_files:
        if not directory.is_dir():
            raise ProjectError(f"{directory} is not there; nothing to delete.")
        if not looks_like_project(directory):
            raise ProjectError(
                f"{directory} does not look like a VEDA project folder -- no "
                "pipeline output and no project_config.json in it. Refusing "
                "to delete it. Remove the project from the list and delete "
                "the folder yourself if that is really what you want.")
        shutil.rmtree(directory)
        removed_files = True
    state["projects"] = [r for r in state.get("projects", [])
                         if r.get("id") != project_id]
    if state.get("last_active") == project_id:
        state["last_active"] = None
    save_state(state, app_dir)
    return removed_files


def looks_like_project(directory):
    """Does this directory hold something VEDA made?

    The guard on deletion. Anything it says yes to is either tool output or
    the app's own metadata, never a directory that merely happens to exist.
    """
    directory = Path(directory)
    if not directory.is_dir():
        return False
    # The stamp comes first because it is the only one of these that is true
    # of a folder VEDA made and nothing has run in yet -- see
    # STAMP_FILENAME.
    if (directory / STAMP_FILENAME).exists():
        return True
    if (directory / "project_config.json").exists():
        return True
    if (directory / "project_data.json").exists():
        return True
    if done_steps(directory):
        return True
    return False


def moved_away(rec):
    """Has this project's data gone missing since it last had some?

    Only true when there *was* progress and now there is none, or the
    directory has vanished. A new project with an empty folder is not moved,
    it is new -- and asking the user to find data that was never written
    would be nonsense.
    """
    directory = Path(rec.get("directory", ""))
    if not directory.is_dir():
        return True
    cached = int((rec.get("stage") or {}).get("done", 0))
    if cached <= 0:
        return False
    return len(done_steps(directory)) == 0


def touch(state, project_id, app_dir=None):
    """Record that a project was opened, and make it the one to restore."""
    rec = get(state, project_id)
    if rec is None:
        return None
    rec["last_opened"] = _now()
    rec["modified"] = _now()
    state["last_active"] = project_id
    try:
        save_state(state, app_dir)
    except OSError:
        pass
    return rec


# --- free space -------------------------------------------------------------

def free_space(directory):
    """(free_bytes, total_bytes) for the filesystem holding a project, or None.

    Reported against the project's own directory rather than the install:
    the whole point of choosing a location is that it can be a different
    disk from the software.
    """
    directory = Path(directory)
    probe = directory if directory.exists() else directory.parent
    try:
        usage = shutil.disk_usage(probe)
        return usage.free, usage.total
    except OSError:
        return None


def human_time(seconds):
    """A duration a person can read, from a tool's elapsed-seconds figure.

    The status file holds a bare float, so a long run rendered as "Elapsed
    time: 9000.0 seconds" -- a number nobody converts in their head while
    reading a page. Anything over a minute keeps its exact seconds in
    brackets as well: a runtime here is sometimes a measurement to quote,
    not only a progress note.

    Anything that is not a finite, non-negative number comes back unchanged,
    which covers the "N/A" the step pages pass when a run predates the
    status file carrying a time.
    """
    try:
        total = float(seconds)
    except (TypeError, ValueError):
        return str(seconds)
    if not math.isfinite(total) or total < 0:
        return str(seconds)
    if total < 60:
        return f"{total:.1f} s".replace(".0 s", " s")
    exact = f" ({total:.0f} s)"
    minutes, secs = divmod(int(round(total)), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours} h {minutes:02d} min{exact}"
    return f"{minutes} min {secs:02d} s{exact}"


def human_bytes(n):
    step = 1024.0
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < step or unit == "TB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= step
    return f"{n:.1f} TB"


#: Below this, a step is likely to fail part-way and leave a half-written
#: result. NetMHCpan alone wrote 43 MB of JSON on a 918-peptide run, DeepLoc
#: pulls 7.3 GB of model weights the first time, and DeepTMHMM's image is
#: 7.7 GB -- so the floor is set by the model downloads, not the output.
LOW_SPACE_BYTES = 5 * 1024 ** 3


def space_warning(directory):
    """A sentence to show before starting a step, or None."""
    info = free_space(directory)
    if info is None:
        return None
    free, total = info
    if free >= LOW_SPACE_BYTES:
        return None
    return (f"Only {human_bytes(free)} free on the disk holding this project "
            f"({human_bytes(total)} total). A step that runs out of space "
            f"part-way leaves a half-written result behind.")


# --- where a folder actually lives ------------------------------------------
# "290 GB free" is not useful on its own: on this machine /home, an external
# USB disk and a mounted share all have different amounts of room, and the
# whole point of choosing a project directory is to put it on the one that
# has space. So every free-space figure is reported together with the mount
# point it was measured on, and the device behind it.

def mount_point(path):
    """The filesystem a path belongs to, whether or not the path exists.

    Walks up until a directory is a mount point, so /media/me/ONETOUCH/work
    reports /media/me/ONETOUCH and not /.
    """
    p = Path(path).expanduser()
    try:
        p = p.resolve()
    except OSError:
        pass
    while True:
        try:
            if os.path.ismount(p):
                return p
        except OSError:
            pass
        if p.parent == p:
            return p
        p = p.parent


def device_for(mount):
    """The device mounted there -- /dev/sda2, a share, or None.

    Read from /proc/mounts rather than shelled out to `df`, which costs a
    process on every page draw.
    """
    target = str(mount)
    try:
        with open("/proc/mounts", encoding="utf-8", errors="replace") as f:
            rows = [line.split() for line in f]
    except OSError:
        return None
    best = None
    for row in rows:
        if len(row) < 2:
            continue
        # /proc/mounts escapes spaces and a few other characters as octal.
        point = row[1].replace("\\040", " ").replace("\\011", "\t")
        if point == target:
            best = row[0]          # later mounts shadow earlier ones
    return best


def space_info(path):
    """Everything needed to say *where* the free space is, or None.

    Keys: free, total, used, used_pct, mount, device, label, low.
    `label` is what to show the user -- the mount point, except on the root
    filesystem where the mount point ("/") says nothing, and the folder's own
    location is more recognisable.
    """
    path = Path(path).expanduser()
    probe = path
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    try:
        usage = shutil.disk_usage(probe)
    except OSError:
        return None
    mount = mount_point(probe)
    device = device_for(mount)
    label = str(mount)
    if label == "/":
        # Everything is "on /" there, which tells the user nothing. Name the
        # first two levels of the path instead: /home/jrf-1, /opt, /srv.
        parts = [p for p in str(probe).split("/") if p]
        label = "/" + "/".join(parts[:2]) if parts else "/"
    return {
        "free": usage.free,
        "total": usage.total,
        "used": usage.total - usage.free,
        "used_pct": int(round(100 * (usage.total - usage.free)
                              / max(usage.total, 1))),
        "mount": str(mount),
        "device": device,
        "label": label,
        "low": usage.free < LOW_SPACE_BYTES,
    }


#: Places worth offering as a starting point in the folder browser. Removable
#: disks and mounted shares are listed by what they are called, because that
#: is how the user thinks of them -- "the ONETOUCH drive", not /media/jrf-1.
#: Filesystem types that mean "this folder is really on another machine".
#: gvfsd-fuse is what a desktop "Connect to Server" produces; fuse.sshfs is
#: what `sshfs` produces; the rest are the classic network mounts.
REMOTE_FSTYPES = ("fuse.sshfs", "fuse.gvfsd-fuse", "fuse.rclone",
                  "nfs", "nfs4", "cifs", "smbfs", "smb3")

#: A desktop SFTP mount names itself like `sftp:host=10.0.0.5,user=bob`.
_GVFS_NAME = re.compile(r"^(?P<scheme>[a-z0-9+.-]+):(?P<args>.*)$", re.I)

#: `sftp://host/path`, and also the `sftp:/host/path` a file manager shows
#: in its location bar, which is the form people copy.
_URI = re.compile(r"^(?P<scheme>[a-z][a-z0-9+.-]*)://?(?P<rest>.*)$", re.I)

#: Schemes that can be mounted and therefore might be resolvable to a path.
MOUNTABLE_SCHEMES = ("sftp", "ssh", "scp", "smb", "cifs", "ftp", "nfs", "dav",
                     "davs", "google-drive")


def _gvfs_root():
    return Path(f"/run/user/{os.getuid()}/gvfs")


def _gvfs_label(name):
    """Turn `sftp:host=10.0.0.5,user=bob` into `SFTP 10.0.0.5`."""
    m = _GVFS_NAME.match(name)
    if not m:
        return name
    args = dict(
        part.split("=", 1) for part in m.group("args").split(",")
        if "=" in part)
    host = args.get("host") or args.get("server") or ""
    scheme = m.group("scheme").upper()
    return f"{scheme} {host}".strip() if host else scheme


def remote_mounts():
    """[(label, Path)] of folders that live on another machine.

    Everything after this point in the pipeline opens files by path, so a
    remote folder is only usable once something has mounted it and given it
    a real one. This finds the mounts that already exist rather than trying
    to make one.
    """
    out, seen = [], set()

    def add(label, path):
        path = Path(path)
        if str(path) in seen:
            return
        seen.add(str(path))
        out.append((label, path))

    try:
        with open("/proc/mounts", "r") as fh:
            entries = [line.split() for line in fh]
    except OSError:
        entries = []

    for parts in entries:
        if len(parts) < 3 or parts[2] not in REMOTE_FSTYPES:
            continue
        # Mount points are escaped in /proc/mounts: a space is \040.
        point = Path(parts[1].replace("\\040", " "))
        if parts[2] == "fuse.gvfsd-fuse":
            # One mount, many servers underneath it -- list those, not it.
            try:
                for child in sorted(point.iterdir()):
                    if child.is_dir():
                        add(_gvfs_label(child.name), child)
            except OSError:
                continue
        else:
            # parts[0] is the remote spec: cxbl@10.0.0.5:/home/cxbl/data
            source = parts[0]
            host = ""
            if ":" in source:
                host = source.split(":", 1)[0].rpartition("@")[2]
            label = point.name or str(point)
            add(f"{label} ({host})" if host else label, point)

    # A desktop mount can appear under the gvfs directory without a separate
    # /proc/mounts line of its own.
    try:
        for child in sorted(_gvfs_root().iterdir()):
            if child.is_dir():
                add(_gvfs_label(child.name), child)
    except OSError:
        pass

    return out


def remote_mount_for(path, mounts=None):
    """The (label, mountpoint) this path sits on, if it is on another machine.

    Used to warn before a run is pointed at one: the pipeline is not a few
    big reads, it is thousands of small writes -- NetMHCpan alone writes a
    file per batch per allele -- and over a network mount that is slow and,
    if the link drops mid-run, fatal to it.

    `mounts` is the answer `remote_mounts()` already gave, for a caller
    asking about several paths at once. Without it the quick-locations
    endpoint scanned the mount table once per shortcut -- twelve times a
    request on this machine -- and each scan lists the GVFS directory,
    which for a live SFTP share is a network round trip. Measured here:
    219 ms cold for the twelve, against one scan's 0.1 ms warm. The worse
    case is a share that is mounted but not answering, where every one of
    those listings waits out the FUSE timeout in turn.
    """
    try:
        target = Path(path).expanduser().resolve()
    except (OSError, RuntimeError):
        return None
    best = None
    for label, mount in (remote_mounts() if mounts is None else mounts):
        try:
            mount_resolved = mount.resolve()
        except (OSError, RuntimeError):
            mount_resolved = mount
        if target == mount_resolved or mount_resolved in target.parents:
            # Longest match wins, for a mount inside another mount.
            if best is None or len(str(mount_resolved)) > len(str(best[1])):
                best = (label, mount_resolved)
    return best


def resolve_uri(raw):
    """Turn `sftp://host/path` into the mounted path, or return None.

    People copy a location out of their file manager's address bar, which
    shows a URI. It is not something that can be opened: the tools this app
    runs are separate processes that take filenames. But when the desktop
    has already mounted that server, the same folder does have a real path,
    and this finds it.
    """
    text = str(raw or "").strip()
    m = _URI.match(text)
    if not m or m.group("scheme").lower() not in MOUNTABLE_SCHEMES:
        return None

    rest = m.group("rest")
    hostpart, _, subpath = rest.partition("/")
    host = hostpart.rpartition("@")[2].partition(":")[0]   # drop user@ and :port
    if not host:
        return None

    scheme = m.group("scheme").lower()
    for _, mount in remote_mounts():
        name = mount.name
        if f"host={host}" not in name:
            continue
        if scheme not in ("ssh", "scp") and not name.lower().startswith(scheme):
            continue
        candidate = mount / subpath if subpath else mount
        if candidate.exists():
            return candidate
        return candidate          # may not exist yet; the caller says so
    return None


def quick_locations(extra=()):
    """[(label, Path)] of likely homes for a project's data."""
    out = []
    seen = set()

    def add(label, p):
        try:
            p = Path(p).expanduser()
        except Exception:
            return
        key = str(p)
        if key in seen or not p.is_dir():
            return
        seen.add(key)
        out.append((label, p))

    for p in extra:
        add(Path(p).name or str(p), p)
    home = Path.home()
    add("Home", home)
    for name in ("Desktop", "Documents", "VEDA"):
        add(name, home / name)
    user = home.name
    for root in (Path("/media") / user, Path("/run/media") / user,
                 Path("/media"), Path("/mnt")):
        try:
            if not root.is_dir():
                continue
            for child in sorted(root.iterdir()):
                if not child.is_dir() or child.name.startswith("."):
                    continue
                if child.name == user:
                    continue   # /media/<user> itself: its children are listed
                add(child.name, child)
        except OSError:
            continue

    # Folders on another machine. They come last because they are the slow
    # ones, and because a mount that has dropped should not sit at the top
    # of the list.
    for label, mount in remote_mounts():
        add(label, mount)

    return out


def subdirectories(path, limit=400):
    """The folders inside `path`, sorted, hidden ones left out.

    Returns (list_of_paths, error_message). An unreadable folder is a normal
    thing to click on -- /root, a share that dropped -- so it comes back as a
    message to show rather than an exception to handle at every call site.
    """
    p = Path(path).expanduser()
    if not p.is_dir():
        return [], f"{p} is not a folder."
    try:
        kids = sorted((c for c in p.iterdir()
                       if c.is_dir() and not c.name.startswith(".")),
                      key=lambda c: c.name.lower())
    except PermissionError:
        return [], f"No permission to look inside {p}."
    except OSError as exc:
        return [], f"Cannot read {p}: {exc}"
    return kids[:limit], None


# --- locking ----------------------------------------------------------------

def _lock_path(directory):
    return Path(directory) / LOCK_FILENAME


def read_lock(directory):
    p = _lock_path(directory)
    if not p.exists():
        return None
    try:
        with open(p) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def lock_is_live(lock, now=None):
    """Is this lock held by something still running?

    A lock is live if its heartbeat is recent. If it claims this machine, the
    process id is checked too, so a server killed with -9 does not keep a
    project locked for the full stale window.
    """
    if not lock:
        return False
    now = now or time.time()
    if now - float(lock.get("heartbeat", 0)) > LOCK_STALE_SECONDS:
        return False
    if lock.get("host") == socket.gethostname():
        pid = lock.get("pid")
        if isinstance(pid, int):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return False
            except PermissionError:
                return True
            except OSError:
                return True
    return True


def held_elsewhere(directory, session_id):
    """A live lock belonging to a different session, or None."""
    lock = read_lock(directory)
    if lock and lock.get("session") != session_id and lock_is_live(lock):
        return lock
    return None


def acquire_lock(directory, session_id):
    """Claim a project, or refresh our own claim.

    Never blocks and never refuses: this reports a clash so the user can
    decide, because the alternative -- locking someone out of their own data
    because a tab crashed -- is worse than two tabs being told to be careful.
    """
    directory = Path(directory)
    if not directory.is_dir():
        return None
    payload = {
        "session": session_id,
        "pid": os.getpid(),
        "host": socket.gethostname(),
        "since": _now(),
        "heartbeat": time.time(),
    }
    existing = read_lock(directory)
    if existing and existing.get("session") == session_id:
        payload["since"] = existing.get("since", payload["since"])
    try:
        fd, tmp = tempfile.mkstemp(dir=str(directory), prefix=".veda_lock_")
        with os.fdopen(fd, "w") as f:
            json.dump(payload, f)
        os.replace(tmp, _lock_path(directory))
    except OSError:
        return None
    return payload


def release_lock(directory, session_id):
    """Drop our own claim, leaving someone else's alone."""
    lock = read_lock(directory)
    if lock and lock.get("session") == session_id:
        try:
            _lock_path(directory).unlink()
        except OSError:
            pass


# --- session glue: moved out -------------------------------------------------
#
# Which project is open, in which view, under which session id used to live
# here, and imported Streamlit to do it. It is now src/session.py.
#
# The split is by lifetime. Everything above this line is the registry: state
# on disk that outlives the browser, that two servers could share, and that
# the tests exercise with an explicit app_dir. What moved is state that exists
# only while somebody is looking at a page, and none of it survives the
# FastAPI rewrite -- the active project becomes a path parameter and the
# session id becomes a request header.
#
# A caller that wants the open project wants src/session.py. A caller that
# wants a named project should be passing its directory in, which is what
# every function here already expects.


def statuses_for(directory):
    """Step label -> "done" / "active" / "pending" / "view"."""
    if directory is None:
        return {label: "pending" for label in STEP_LABELS}
    done = done_steps(directory)
    nxt = next_step(done)
    has_results = bool(done - {"1. Upload & Filter"})
    out = {}
    for label in STEP_LABELS:
        if label in PIPELINE_STEPS:
            out[label] = ("done" if label in done
                          else "active" if label == nxt else "pending")
        else:
            out[label] = "view" if has_results else "pending"
    return out
