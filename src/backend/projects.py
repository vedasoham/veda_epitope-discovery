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
import os
import re
import shutil
import socket
import tempfile
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

from backend import results as tool_results

#: The registry, hidden, in the app directory. Named with a leading dot so it
#: does not clutter a listing of the install.
STATE_FILENAME = ".veda_projects.json"

#: Written inside a project while it is open, so a second tab or a second
#: machine on a shared drive is noticed rather than quietly interleaving
#: writes into the same results.
LOCK_FILENAME = ".veda_lock.json"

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


def done_steps(directory):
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

def state_path(app_dir=None):
    """Where the registry lives.

    The app directory, as asked for -- but an install can sit somewhere the
    user cannot write (a system prefix, a read-only mount), and losing the
    project list to that is worse than putting it beside the rest of VEDA's
    own state. Falls back to $VEDA_HOME, then the home directory.
    """
    if app_dir is None:
        from config import PROJECT_ROOT
        app_dir = PROJECT_ROOT
    app_dir = Path(app_dir)
    if os.access(app_dir, os.W_OK):
        return app_dir / STATE_FILENAME
    home = Path(os.environ.get("VEDA_HOME") or (Path.home() / ".veda"))
    try:
        home.mkdir(parents=True, exist_ok=True)
    except OSError:
        home = Path.home()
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
        return blank_state()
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


def create(state, name, directory, app_dir=None):
    """Register a new project and make its directory.

    A directory that already holds pipeline output is accepted rather than
    refused -- that is how an analysis run before this version, or copied
    from a colleague, gets adopted -- but it is reported back so the caller
    can say so.
    """
    name = str(name or "").strip()
    if not name:
        raise ProjectError("Give the project a name.")
    path = validate_directory(directory)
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


def duplicate(state, project_id, new_name, directory, copy_data=False,
              app_dir=None):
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

    rec, _ = create(state, new_name, directory, app_dir=app_dir)
    dest = Path(rec["directory"])
    try:
        if copy_data:
            for item in src_dir.iterdir():
                if item.name in (LOCK_FILENAME,):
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


# --- session glue -----------------------------------------------------------

ACTIVE_KEY = "veda_active_project"
VIEW_KEY = "veda_view"
SESSION_KEY = "veda_session_id"


def _session():
    """Streamlit's session state, or None when running headless."""
    try:
        import streamlit as st
        _ = st.session_state
        return st.session_state
    except Exception:
        return None


def session_id():
    """An id for this browser session, for the lock files."""
    state = _session()
    if state is None:
        return f"headless-{os.getpid()}"
    if not state.get(SESSION_KEY):
        state[SESSION_KEY] = f"{socket.gethostname()}-{os.getpid()}-{int(time.time()*1000)%100000}"
    return state[SESSION_KEY]


def app_state():
    """The registry for this run of the script, cached in session state.

    Re-read from disk whenever the home page asks for it (see `refresh`), but
    held between reruns so every widget interaction does not re-parse it.
    """
    state = _session()
    if state is None:
        return load_state()
    if "veda_registry" not in state:
        state["veda_registry"] = load_state()
    return state["veda_registry"]


def reload_app_state():
    state = _session()
    data = load_state()
    if state is not None:
        state["veda_registry"] = data
    return data


def active_id():
    state = _session()
    return state.get(ACTIVE_KEY) if state else None


def active_record():
    rec_id = active_id()
    if not rec_id:
        return None
    return get(app_state(), rec_id)


def active_dir():
    """Where the app reads and writes right now.

    Falls back to the install's own `data/`, which is what every path in the
    app meant before projects existed -- so a code path reached without an
    open project behaves as it used to rather than raising.
    """
    rec = active_record()
    if rec and rec.get("directory"):
        return Path(rec["directory"])
    from config import DATA_DIR
    return Path(DATA_DIR)


def set_active(project_id):
    state = _session()
    if state is not None:
        state[ACTIVE_KEY] = project_id


def current_view():
    state = _session()
    if state is None:
        return "home"
    view = state.get(VIEW_KEY)
    if view not in ("home", "pipeline"):
        view = "home"
    if view == "pipeline" and active_record() is None:
        return "home"
    return view


def set_view(view):
    state = _session()
    if state is not None:
        state[VIEW_KEY] = view if view in ("home", "pipeline") else "home"


def open_project(rec, step=None):
    """Open a project at a step, and remember it as the one to restore."""
    if rec is None:
        return
    set_active(rec["id"])
    set_view("pipeline")
    state = _session()
    stage = rec.get("stage") or {}
    if state is not None:
        state["pipeline_step_radio"] = step or stage.get("next") or PIPELINE_STEPS[0]
    registry = app_state()
    touch(registry, rec["id"])


def go_home():
    rec = active_record()
    if rec:
        release_lock(Path(rec.get("directory", "")), session_id())
    set_view("home")
    set_active(None)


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
