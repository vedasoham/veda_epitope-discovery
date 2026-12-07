"""Every file the app runs is valid Python.

This exists because a commit went in with `main.py` unparseable and the
whole suite still passed: nothing imported it. `main.py` is a Streamlit
script, not a module -- importing it executes the page -- so it cannot be
imported in a test. Compiling it is the part that can be checked, and it is
the part that was broken: an edit applied at a fixed indentation to four
call sites that were not all at the same depth.

The modules that *can* be imported are, as well, so that a missing name or
a circular import is caught here rather than on the page.
"""

import py_compile
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parent.parent / "src"

#: Every Python file under src/, including the Streamlit entry points.
SOURCES = sorted(
    path for path in SRC.rglob("*.py")
    if "__pycache__" not in path.parts
)

#: The importable ones: everything except the Streamlit scripts, which run a
#: page as a side effect of being imported.
PAGE_SCRIPTS = {"main.py", "dashboard.py"}
MODULES = [
    ".".join(path.relative_to(SRC).with_suffix("").parts)
    for path in SOURCES
    if path.name not in PAGE_SCRIPTS and path.name != "__init__.py"
]


def test_there_are_sources_to_check():
    """A glob that matches nothing would make every test below vacuous."""
    assert len(SOURCES) > 20, SOURCES


@pytest.mark.parametrize(
    "path", SOURCES, ids=[str(p.relative_to(SRC)) for p in SOURCES])
def test_the_file_compiles(path, tmp_path):
    try:
        py_compile.compile(str(path), cfile=str(tmp_path / "out.pyc"),
                           doraise=True)
    except py_compile.PyCompileError as exc:
        pytest.fail(str(exc))


@pytest.mark.parametrize("name", MODULES)
def test_the_module_imports(name):
    pytest.importorskip("streamlit")
    __import__(name)


# --- the Phase 0 invariant --------------------------------------------------
# `backend/` is the half of the app that a FastAPI request handler will call.
# The whole point of the extraction work is that it does not depend on there
# being a browser attached, and the way that rule gets broken is not by a
# deliberate decision -- it is by one `import streamlit` added to one module
# in order to show one error message, which then spreads.
#
# Checked against the syntax tree rather than with a grep, because the import
# that matters most is the one hidden inside a function body to dodge a
# circular import. That is exactly how it got in last time.

BACKEND = SRC / "backend"

BACKEND_SOURCES = sorted(
    path for path in BACKEND.rglob("*.py")
    if "__pycache__" not in path.parts
)


def _imported_names(path):
    """Every module name imported anywhere in a file, nesting included."""
    import ast
    tree = ast.parse(path.read_text(), filename=str(path))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def test_there_are_backend_sources_to_check():
    assert len(BACKEND_SOURCES) > 10, BACKEND_SOURCES


@pytest.mark.parametrize(
    "path", BACKEND_SOURCES,
    ids=[str(p.relative_to(SRC)) for p in BACKEND_SOURCES])
def test_the_backend_does_not_import_streamlit(path):
    offenders = {n for n in _imported_names(path)
                 if n == "streamlit" or n.startswith("streamlit.")}
    assert not offenders, (
        f"{path.relative_to(SRC)} imports {sorted(offenders)}. Rendering "
        f"belongs in src/, next to ui.py and widgets.py; this package has to "
        f"stay callable without a browser.")


@pytest.mark.parametrize(
    "path", BACKEND_SOURCES,
    ids=[str(p.relative_to(SRC)) for p in BACKEND_SOURCES])
def test_the_backend_does_not_reach_back_into_the_ui(path):
    """No backend module may import main, dashboard, ui, widgets or session.

    `session.py` is the one worth naming: it holds the open project, and a
    backend module that asks it which project is open is a backend module
    that cannot answer a request about any other one.
    """
    ui_modules = {"main", "dashboard", "ui", "widgets", "session", "ui_logic"}
    offenders = {n for n in _imported_names(path)
                 if n.split(".")[0] in ui_modules}
    assert not offenders, (
        f"{path.relative_to(SRC)} imports {sorted(offenders)}. Pass what it "
        f"needs in as an argument instead.")
