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

from backend import results as tool_results
from backend.services import fsinfo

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

#: Never exported, whatever the mode: the lock is about this machine, and the
#: caches are rebuildable and large.
EXPORT_SKIP = {LOCK_FILENAME, "__pycache__", ".git", ".ipynb_checkpoints"}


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


def remote_mount_for(path):
    """The (label, mountpoint) this path sits on, if it is on another machine.

    Used to warn before a run is pointed at one: the pipeline is not a few
    big reads, it is thousands of small writes -- NetMHCpan alone writes a
    file per batch per allele -- and over a network mount that is slow and,
    if the link drops mid-run, fatal to it.
    """
    try:
        target = Path(path).expanduser().resolve()
    except (OSError, RuntimeError):
        return None
    best = None
    for label, mount in remote_mounts():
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
