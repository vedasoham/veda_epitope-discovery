"""Shared fixtures.

`src/` goes on sys.path rather than the repository root, because the app runs
with `src/` as its working directory: inside VEDA, `from backend import
parsers` is the real import path, and tests that import it any other way
would be testing a different module object.
"""

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SRC = REPO / "src"
FIXTURES = Path(__file__).resolve().parent / "fixtures"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


@pytest.fixture(autouse=True)
def _clear_fs_cache():
    """Nothing is remembered across tests.

    `services.fsinfo` caches "does this file exist" and "which steps have
    output" for ten seconds, because those questions are network round trips
    on a project held on a mounted share. A test that writes a file and then
    asks about it would otherwise get the answer from before the write --
    and would get it only sometimes, depending on how fast the suite ran.
    """
    from backend.services import fsinfo
    fsinfo.invalidate()
    yield
    fsinfo.invalidate()


@pytest.fixture
def fixtures():
    return FIXTURES


@pytest.fixture
def app_dir(tmp_path):
    """A throwaway stand-in for the VEDA application directory.

    Every projects.* call in these tests passes this. The registry functions
    default `app_dir` to None, which resolves to the real `~/.veda` state
    file -- a test that forgets the argument does not fail, it overwrites the
    user's actual project list. That has happened once already.
    """
    d = tmp_path / "veda_app"
    d.mkdir()
    return d


@pytest.fixture
def project_tree(tmp_path):
    """A project directory shaped like a real one, with no real data in it.

    Only the parts the tests read are present; `results.summary()` is
    expected to report the rest as missing, which is itself worth asserting.
    """
    root = tmp_path / "run"
    (root / "netmhcpan").mkdir(parents=True)
    (root / "netmhciipan").mkdir(parents=True)
    (root / "deeploc2").mkdir(parents=True)
    (root / "inputs").mkdir(parents=True)

    (root / "deeploc2" / "results.csv").write_text(
        "Protein_ID,Localizations,Signals\n"
        "SYNTH001,Cytoplasm,\n"
        "SYNTH002,Cell membrane,Signal peptide\n"
    )
    (root / "peptide.fasta").write_text(
        ">SYNTH001|peptide 1\nMKTAYIAKQR\n"
        ">SYNTH002|peptide 2\nQLVEAGGGLV\n"
    )
    return root
