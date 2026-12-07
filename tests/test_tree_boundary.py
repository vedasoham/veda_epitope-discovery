"""The rules that keep this tree what it is.

Both of these are structural promises the project made, and both are the
kind that decay silently. An accidental `import streamlit` would work on a
developer's machine, where the old tree's environment is often on the path,
and fail on a clean install. A path that reaches into the Streamlit checkout
would work here and nowhere else.
"""

import ast
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parent.parent / "veda"
SOURCES = sorted(PACKAGE.rglob("*.py"))

#: The sibling checkout. Named as a string rather than built from a path, so
#: this test does not itself depend on the layout it is policing.
OLD_TREE_MARKERS = ("veda_git", "src/backend", "src.backend")


def imported_names(path):
    """Every module name imported anywhere in the file, including in a
    function body -- a deferred import is still an import."""
    tree = ast.parse(path.read_text(), filename=str(path))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            found.add(node.module.split(".")[0])
    return found


def test_there_are_sources_to_check():
    """Guards the guard: an empty glob would make both tests vacuous."""
    assert len(SOURCES) > 20


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_nothing_imports_streamlit(path):
    assert "streamlit" not in imported_names(path)


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_nothing_reaches_into_the_streamlit_checkout(path):
    """No code path here may read, import from or write to the old tree.

    The two trees share no code at runtime -- no symlink, no submodule, no
    import across the boundary. The Phase 0 services were copied, and that
    copy is the migration.
    """
    text = path.read_text()
    for marker in OLD_TREE_MARKERS:
        for number, line in enumerate(text.splitlines(), 1):
            stripped = line.strip()
            if marker in stripped and not stripped.startswith("#"):
                pytest.fail(f"{path.name}:{number} mentions {marker!r}: {stripped}")
