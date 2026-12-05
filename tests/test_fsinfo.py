"""Remembering what is on disk, briefly.

The page redraws on every click and asks the same questions each time. On a
project held on a mounted share those questions are network round trips,
which is where the reported two-to-three-second lag came from. These tests
pin the two properties that make caching them safe: an answer is reused,
and anything that changes the folder on purpose can throw it away.
"""

import time

import pytest

from backend.services import fsinfo


@pytest.fixture(autouse=True)
def clean():
    fsinfo.invalidate()
    yield
    fsinfo.invalidate()


# --- cached() ---------------------------------------------------------------

def test_the_answer_is_reused_rather_than_recomputed():
    calls = []

    def ask():
        calls.append(1)
        return "answer"

    assert fsinfo.cached(("kind", "a"), ask) == "answer"
    assert fsinfo.cached(("kind", "a"), ask) == "answer"
    assert len(calls) == 1


def test_different_keys_are_different_questions():
    assert fsinfo.cached(("kind", "a"), lambda: 1) == 1
    assert fsinfo.cached(("kind", "b"), lambda: 2) == 2


def test_the_answer_expires():
    calls = []
    fsinfo.cached(("kind", "a"), lambda: calls.append(1), ttl=0.05)
    time.sleep(0.1)
    fsinfo.cached(("kind", "a"), lambda: calls.append(1), ttl=0.05)
    assert len(calls) == 2


def test_a_falsey_answer_is_still_an_answer():
    """`exists()` returning False must not be mistaken for a cache miss."""
    calls = []

    def ask():
        calls.append(1)
        return False

    assert fsinfo.cached(("kind", "a"), ask) is False
    assert fsinfo.cached(("kind", "a"), ask) is False
    assert len(calls) == 1


def test_invalidate_forgets_everything():
    fsinfo.cached(("kind", "a"), lambda: 1)
    fsinfo.invalidate()
    assert fsinfo.cached(("kind", "a"), lambda: 2) == 2


def test_invalidate_with_a_prefix_leaves_other_kinds_alone():
    fsinfo.cached(("steps", "a"), lambda: 1)
    fsinfo.cached(("info", "a"), lambda: 1)
    fsinfo.invalidate(prefix="steps")
    assert fsinfo.cached(("steps", "a"), lambda: 2) == 2
    assert fsinfo.cached(("info", "a"), lambda: 2) == 1


# --- info() -----------------------------------------------------------------

def test_info_reports_a_real_file(tmp_path):
    path = tmp_path / "results.csv"
    path.write_text("abcde")
    assert fsinfo.info(path) == (True, 5, False)


def test_info_reports_a_directory_as_one(tmp_path):
    present, _, is_dir = fsinfo.info(tmp_path)
    assert (present, is_dir) == (True, True)


def test_info_on_a_missing_path_is_not_an_error(tmp_path):
    assert fsinfo.info(tmp_path / "nope") == (False, 0, False)


def test_exists_shares_its_answer_with_info(tmp_path):
    path = tmp_path / "f"
    path.write_text("x")
    assert fsinfo.exists(path) is True
    # Deleted behind the cache's back: both still say it is there, which is
    # the documented trade and the reason invalidate() exists.
    path.unlink()
    assert fsinfo.exists(path) is True
    fsinfo.invalidate()
    assert fsinfo.exists(path) is False


def test_a_file_that_appears_is_seen_once_the_cache_is_cleared(tmp_path):
    path = tmp_path / "later.csv"
    assert fsinfo.exists(path) is False
    path.write_text("done")
    fsinfo.invalidate()
    assert fsinfo.exists(path) is True


# --- the step list ----------------------------------------------------------

def test_done_steps_is_cached_and_cleared_by_forget(tmp_path, monkeypatch):
    """The sidebar's step list, which was most of the per-click delay."""
    from backend import projects

    scans = []
    real = projects._scan_done_steps

    def counted(directory):
        scans.append(str(directory))
        return real(directory)

    monkeypatch.setattr(projects, "_scan_done_steps", counted)

    projects.done_steps(tmp_path)
    projects.done_steps(tmp_path)
    projects.done_steps(tmp_path)
    assert len(scans) == 1, "the folder was scanned again for the same page"

    projects.forget(tmp_path)
    projects.done_steps(tmp_path)
    assert len(scans) == 2


def test_done_steps_still_reports_what_is_there(tmp_path):
    """Caching must not change the answer, only how often it is computed."""
    from backend import projects

    assert projects.done_steps(tmp_path) == set()

    (tmp_path / "deeploc2").mkdir()
    (tmp_path / "deeploc2" / "results.csv").write_text(
        "Protein_ID,Localizations\nSYNTH001,Cytoplasm\n")
    projects.forget(tmp_path)
    assert "5. DeepLoc2" in projects.done_steps(tmp_path)
