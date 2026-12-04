"""Input widgets that Streamlit does not have: a folder picker, mainly.

Kept apart from `ui.py`, which builds HTML strings and imports no Streamlit,
and from `main.py`, which is already long enough. Everything here draws and
returns what the user chose.

*Why a browser at all.* Choosing where a project's data lives was a text box
asking for a full path. That is the one question in the app the user cannot
answer from memory -- the external disk is mounted at some
`/media/<user>/<label>` they have never typed, and a typo there creates a
project in a folder nobody will look in again. Streamlit cannot open the
operating system's file dialog (the server and the browser are not the same
machine, and may not even be the same computer), so the filesystem is walked
server-side and offered as a list. Typing a path by hand is still there,
behind a link, for the cases where it is quicker.
"""

import os
from pathlib import Path

import streamlit as st

import ui
from backend import projects as projects_mod

#: How many folders to draw as buttons before asking the user to filter.
#: Each button is a round trip's worth of HTML; a home directory with 400
#: subfolders is a page that takes a noticeable moment to render.
MAX_ROWS = 60


def _rerun():
    if hasattr(st, "rerun"):
        st.rerun()
    else:                                    # pragma: no cover - old Streamlit
        st.experimental_rerun()


def _state(key, suffix, default):
    full = f"{key}__{suffix}"
    if full not in st.session_state:
        st.session_state[full] = default
    return full


def _goto(key, path):
    """Move the browser into `path`, and ask for the filter box to be cleared.

    The filter cannot be cleared here: Streamlit refuses an assignment to a
    widget's own key once that widget has been drawn this run, and the folder
    buttons that call this are drawn after the filter box. So the clearing is
    left as a note for the next run, which does it before the box exists.
    """
    st.session_state[f"{key}__dir"] = str(path)
    st.session_state[f"{key}__clear_filter"] = True


def _browse(key, start):
    """The browsing half: quick places, a breadcrumb, and what is inside.

    Returns the folder currently being looked at.
    """
    dir_key = _state(key, "dir", str(start))
    current = Path(st.session_state[dir_key])
    if not current.is_dir():
        # The folder was deleted or a drive was unplugged between two clicks.
        current = Path.home()
        st.session_state[dir_key] = str(current)

    # "Go to" is a dropdown, not a grid of buttons. The buttons were three to
    # a row and capped at nine, which was fine for Home/Desktop/Documents and
    # wrong as soon as a machine had several disks: every removable drive and
    # every mounted network folder added another large block, and anything
    # past the ninth was simply not offered. A list costs one line whatever
    # is plugged in.
    quick_key = _state(key, "quick", -1)
    if st.session_state.pop(f"{key}__reset_quick", False):
        # Put it back to the prompt, so the same place can be picked twice.
        # Before the widget is drawn, for the reason given in _goto().
        st.session_state[quick_key] = -1

    places = projects_mod.quick_locations()
    if places:
        def _place_label(i):
            if i < 0:
                return "Go to a place…"
            label, path = places[i]
            return f"{label}  ·  {path}"

        st.selectbox(
            "Go to", [-1] + list(range(len(places))), key=quick_key,
            format_func=_place_label, label_visibility="collapsed",
            help="Home and Desktop, any disk or drive that is plugged in, "
                 "and any network folder that is mounted.")
        picked = st.session_state[quick_key]
        if picked is not None and picked >= 0:
            target = places[picked][1]
            st.session_state[f"{key}__reset_quick"] = True
            if str(target) != st.session_state[dir_key]:
                _goto(key, target)
            _rerun()

    st.markdown(ui.crumb(str(current)), unsafe_allow_html=True)

    if st.session_state.pop(f"{key}__clear_filter", False):
        st.session_state[f"{key}__filter"] = ""

    up_col, filter_col = st.columns([1, 2.4])
    with up_col:
        if st.button("Up one level", key=f"{key}_up",
                     use_container_width=True,
                     disabled=current.parent == current):
            _goto(key, current.parent)
            _rerun()
    kids, problem = projects_mod.subdirectories(current)
    with filter_col:
        filter_key = _state(key, "filter", "")
        needle = st.text_input(
            "Filter", key=filter_key, label_visibility="collapsed",
            placeholder=f"Filter {len(kids)} folders"
            if len(kids) > 12 else "Filter")
    if needle:
        kids = [k for k in kids if needle.lower() in k.name.lower()]

    if problem:
        st.warning(problem, icon=":material/lock:")
    elif not kids:
        st.caption("No folders inside this one."
                   if not needle else "Nothing matches that filter.")
    else:
        shown = kids[:MAX_ROWS]
        # `key=` puts a class of `st-key-vedafolders_<key>` on the container,
        # which is the only reliable hook CSS has on a Streamlit element: a
        # bare <div> written with st.markdown is closed again immediately and
        # never contains the widgets that follow it.
        with st.container(height=min(248, 52 + 33 * len(shown)), border=True,
                          key=f"vedafolders_{key}"):
            for child in shown:
                if st.button(child.name, key=f"{key}_in_{child}",
                             icon=":material/folder:",
                             use_container_width=True, help=str(child)):
                    _goto(key, child)
                    _rerun()
        if len(kids) > MAX_ROWS:
            st.caption(f"Showing {MAX_ROWS} of {len(kids)}. "
                       "Type in the filter box to narrow it down.")
    return current


def directory_picker(key, *, mode="new", start=None, suggest_name="",
                     prompt="Where should its data live?",
                     manual_label="or add the path manually"):
    """Pick a folder. Returns the absolute path as a string, or ''.

    mode="new"      browse to a parent, then name the folder to create in it
    mode="existing" browse to the folder itself

    The browser is the primary route and is shown first; the typed box only
    appears once the user asks for it, on the right of the browser, and takes
    precedence while it has something in it.
    """
    if start is None:
        start = Path.home()
    manual_key = _state(key, "manual", False)
    typed_key = _state(key, "typed", "")

    # Same rule, and the same answer, as the filter box in _browse(): once a
    # widget has been drawn this run its key cannot be assigned to, and the
    # "Use the browser instead" button sits below the box it clears. So that
    # button leaves a note and the next run acts on it here, before the box
    # exists. Clearing matters because the typed path takes precedence over
    # the browser while it has anything in it -- a leftover value would
    # quietly override the folder the user went back to pick.
    if st.session_state.pop(f"{key}__clear_typed", False):
        st.session_state[typed_key] = ""

    st.markdown(f'<div class="veda-pick-head">{ui._esc(prompt)}</div>',
                unsafe_allow_html=True)

    if st.session_state[manual_key]:
        browse_col, manual_col = st.columns([1.35, 1], gap="medium")
    else:
        browse_col, manual_col = st.container(), None

    with browse_col:
        current = _browse(key, start)
        chosen = current
        if mode == "new":
            name_key = _state(key, "folder", "")
            default = projects_mod.slugify(suggest_name or "", fallback="")
            folder = st.text_input(
                "Folder to create inside it", key=name_key,
                placeholder=default or "folder name",
                help="Left empty, the project is created directly in the "
                     "folder shown above.")
            folder = (folder or default).strip().strip("/")
            chosen = current / folder if folder else current

    if manual_col is not None:
        with manual_col:
            st.markdown('<div class="veda-pick-head">Type the path</div>',
                        unsafe_allow_html=True)
            typed = st.text_area(
                "Full path", key=typed_key, height=96,
                label_visibility="collapsed",
                placeholder=str(Path.home() / "VEDA" /
                                (projects_mod.slugify(suggest_name)
                                 if suggest_name else "my-project")))
            st.caption(
                "A full path, starting with `/`. Used instead of the browser "
                "while there is something here." if mode == "new" else
                "A full path to the folder that already holds the data.")
            if typed.strip():
                chosen = Path(typed.strip()).expanduser()
            if st.button("Use the browser instead", key=f"{key}_manual_off",
                         type="tertiary"):
                st.session_state[manual_key] = False
                st.session_state[f"{key}__clear_typed"] = True
                _rerun()
    else:
        if st.button(manual_label, key=f"{key}_manual_on", type="tertiary"):
            st.session_state[manual_key] = True
            _rerun()

    chosen_str = str(chosen) if str(chosen) not in (".", "") else ""
    if chosen_str:
        st.markdown(ui.destination_line(chosen_str, Path(chosen_str).exists()),
                    unsafe_allow_html=True)
        st.markdown(ui.space_line(projects_mod.space_info(chosen_str)),
                    unsafe_allow_html=True)
        remote = projects_mod.remote_mount_for(chosen_str)
        if remote:
            st.info(
                f"This folder is on **{remote[0]}**, not on this machine. "
                "Good for keeping results somewhere with room; slower for "
                "running in, because the pipeline writes thousands of small "
                "files rather than a few big ones. If the connection drops "
                "part-way, the step running at the time fails.",
                icon=":material/cloud:")
        if mode == "new" and not os.access(
                _nearest_existing(Path(chosen_str)), os.W_OK):
            st.warning(
                f"Nothing can be written inside "
                f"{_nearest_existing(Path(chosen_str))}. Pick another place "
                "or create the folder yourself first.",
                icon=":material/lock:")
    return chosen_str


def _nearest_existing(path):
    while not path.exists() and path.parent != path:
        path = path.parent
    return path
