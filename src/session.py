"""Which project is open, in which tab, looking at what.

This is the Streamlit half of what used to be the tail of
`backend/projects.py`. It was moved out because of what it is, not where it
sat: a project *registry* is durable state on disk that two servers could
share, whereas "the project this browser tab currently has open" exists only
for as long as somebody is looking at it. Those are different lifetimes and
they were sharing a module -- which is why `backend/projects.py`, the most
heavily tested module in the codebase, imported Streamlit at the bottom.

It does not survive the rewrite, and that is the point of naming it
`session.py` rather than folding it into `main.py`. In FastAPI none of this
is server state at all:

    active project   ->  a project_id in the request path
    current view     ->  the client's route
    session id       ->  an X-VEDA-Session-Id header, a UUID the browser tab
                         generates once and sends with every request
    registry cache   ->  gone; the handler reads it, or a cache keyed on the
                         file's mtime does

The lock files are the part that genuinely crosses over. `session_id()` is
what `acquire_lock` writes into a project folder so that a second tab, or a
second machine on the same share, is told who has it open rather than
quietly corrupting a run. Whatever generates that id, it has to stay stable
for one user's session and differ between two.
"""

import os
import socket
import time
from pathlib import Path

from backend import projects

ACTIVE_KEY = "veda_active_project"
VIEW_KEY = "veda_view"
SESSION_KEY = "veda_session_id"
REGISTRY_KEY = "veda_registry"
STEP_KEY = "pipeline_step_radio"

VIEWS = ("home", "pipeline")


def _state():
    """Streamlit's session state, or None when running headless.

    None is a supported answer, not an error path: `veda-doctor`, the
    packaging scripts and the tests all import this module's callers with no
    browser attached, and every function below has a defined headless
    answer.
    """
    try:
        import streamlit as st
        _ = st.session_state
        return st.session_state
    except Exception:
        return None


def session_id():
    """An id for this browser session, for the lock files.

    Stable for the life of a tab and different between two, which is exactly
    what `projects.acquire_lock` needs in order to tell "I already have this
    open" from "somebody else does". Headless callers get a PID-based id so
    that a script cannot collide with a live session.
    """
    state = _state()
    if state is None:
        return f"headless-{os.getpid()}"
    if not state.get(SESSION_KEY):
        state[SESSION_KEY] = (
            f"{socket.gethostname()}-{os.getpid()}-"
            f"{int(time.time() * 1000) % 100000}")
    return state[SESSION_KEY]


# --- the registry, held across reruns ---------------------------------------

def app_state():
    """The project registry for this run of the script.

    Re-read from disk whenever the home page asks for it (see
    `reload_app_state`), but held between reruns so that every widget
    interaction does not re-parse it.
    """
    state = _state()
    if state is None:
        return projects.load_state()
    if REGISTRY_KEY not in state:
        state[REGISTRY_KEY] = projects.load_state()
    return state[REGISTRY_KEY]


def reload_app_state():
    """Re-read the registry from disk and keep the fresh copy."""
    state = _state()
    data = projects.load_state()
    if state is not None:
        state[REGISTRY_KEY] = data
    return data


# --- which project ----------------------------------------------------------

def active_id():
    state = _state()
    return state.get(ACTIVE_KEY) if state else None


def active_record():
    rec_id = active_id()
    if not rec_id:
        return None
    return projects.get(app_state(), rec_id)


def set_active(project_id):
    state = _state()
    if state is not None:
        state[ACTIVE_KEY] = project_id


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


# --- which view -------------------------------------------------------------

def current_view():
    """"home" or "pipeline", and never "pipeline" without a project.

    The second half of that is load-bearing: a project opened in one tab and
    deleted in another leaves this tab pointing at a record that is gone, and
    the pipeline view would render against a directory that no longer
    exists.
    """
    state = _state()
    if state is None:
        return "home"
    view = state.get(VIEW_KEY)
    if view not in VIEWS:
        view = "home"
    if view == "pipeline" and active_record() is None:
        return "home"
    return view


def set_view(view):
    state = _state()
    if state is not None:
        state[VIEW_KEY] = view if view in VIEWS else "home"


# --- moving between them ----------------------------------------------------

def open_project(rec, step=None):
    """Open a project at a step, and remember it as the one to restore."""
    if rec is None:
        return
    set_active(rec["id"])
    set_view("pipeline")
    state = _state()
    stage = rec.get("stage") or {}
    if state is not None:
        state[STEP_KEY] = (step or stage.get("next")
                           or projects.PIPELINE_STEPS[0])
    touch_active(rec["id"])


def touch_active(project_id):
    """Record that this project was just used, for the home page's ordering."""
    projects.touch(app_state(), project_id)


def go_home():
    """Close the open project, releasing its lock on the way out.

    The release has to happen here rather than on a timer: a project folder
    on a share that is left locked by a tab somebody closed is a project
    nobody else can open until the lock goes stale.
    """
    rec = active_record()
    if rec:
        projects.release_lock(Path(rec.get("directory", "")), session_id())
    set_view("home")
    set_active(None)
