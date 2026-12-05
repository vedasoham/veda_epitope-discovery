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
