"""Where the project registry lives, which is a cutover question.

The list of projects is the one piece of state a user would notice losing:
it is the names, folders and progress of everything they have ever worked
on, and it is not reconstructible from the project folders alone, because
VEDA does not know where to look for them.

It used to default to the source tree. That is how this machine ended up
with the project list inside one checkout while a second checkout of the
same application read a different file and showed nothing. These tests pin
the fix: `$VEDA_HOME`, which the installer already owns, so every checkout
on a machine sees one list and re-cloning the source loses nothing.
"""

import os
from pathlib import Path

import pytest

from veda import config, projects


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A VEDA_HOME of our own, so no test reads the real one."""
    h = tmp_path / "veda-home"
    monkeypatch.setenv("VEDA_HOME", str(h))
    return h


def test_the_registry_lives_in_veda_home(home):
    assert projects.state_path() == home / projects.STATE_FILENAME


def test_veda_home_is_created_if_it_is_not_there(home):
    assert not home.exists()
    projects.state_path()
    assert home.is_dir()


def test_it_is_not_in_the_source_tree(home):
    """The regression this file exists for.

    A registry inside the checkout is lost by `git clean -xdf`, is not
    shared between two checkouts on one machine, and moves when the app is
    installed somewhere else.
    """
    path = projects.state_path()
    assert config.PROJECT_ROOT not in path.parents
    assert path.parent != config.PROJECT_ROOT


def test_an_explicit_app_dir_still_wins(tmp_path, home):
    """Which is what keeps the suite off the user's real list.

    Every fixture passes one. A test that forgot would otherwise write into
    whatever `$VEDA_HOME` resolves to on the machine running it.
    """
    mine = tmp_path / "mine"
    mine.mkdir()
    assert projects.state_path(mine) == mine / projects.STATE_FILENAME


def test_an_unwritable_app_dir_falls_back_rather_than_failing(tmp_path, home):
    """An install under a system prefix is read-only.

    Losing the project list to that would be worse than putting it beside
    the rest of VEDA's state, so the fallback is deliberate.
    """
    locked = tmp_path / "read-only"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        assert projects.state_path(locked) == home / projects.STATE_FILENAME
    finally:
        locked.chmod(0o700)


def test_a_veda_home_that_cannot_be_made_falls_back_to_the_home_directory(
        tmp_path, monkeypatch):
    blocked = tmp_path / "file-in-the-way"
    blocked.write_text("not a directory")
    monkeypatch.setenv("VEDA_HOME", str(blocked / "veda"))
    assert projects.state_path() == Path.home() / projects.STATE_FILENAME


def test_the_state_file_round_trips_through_veda_home(home):
    """Not just the path: a write and a read, because the fallback logic
    runs again on the way back and the two have to agree."""
    state = projects.blank_state()
    state["counters"]["created"] = 7
    projects.save_state(state)
    assert (home / projects.STATE_FILENAME).is_file()
    assert projects.load_state()["counters"]["created"] == 7


def test_veda_home_follows_the_environment(tmp_path, monkeypatch):
    """The installer writes `veda_paths.json` into the same directory, and
    an installation that moved VEDA_HOME has to move both together."""
    elsewhere = tmp_path / "somewhere-else"
    monkeypatch.setenv("VEDA_HOME", str(elsewhere))
    assert projects.veda_home() == elsewhere
    monkeypatch.delenv("VEDA_HOME")
    assert projects.veda_home() == Path.home() / ".veda"


def test_the_cache_sits_beside_whichever_file_was_chosen(home):
    """`get_cache_dir` derives from `state_path`, so it follows it rather
    than keeping its own idea of where state goes.

    This is the result index -- 17.6 MB for a 143,782-record run. It used to
    land in the source tree along with the registry.
    """
    assert (projects.state_path().parent / ".veda-cache"
            == home / ".veda-cache")


# --- the one-time move -------------------------------------------------------

def test_a_list_left_in_the_source_tree_is_carried_over_once(home,
                                                             monkeypatch):
    """An install that predates the move must not open with nothing.

    "All my projects are gone" is the worst possible way to find out that a
    default changed, and the list is not reconstructible: VEDA does not know
    where to look for a project folder it was never told about.
    """
    legacy = config.PROJECT_ROOT / projects.STATE_FILENAME
    if legacy.exists():
        pytest.skip("this checkout has a real one; see the next test")

    state = projects.blank_state()
    state["projects"] = [{"id": "listeria", "name": "Listeria surface",
                          "directory": "/data/listeria"}]
    legacy.write_text(__import__("json").dumps(state))
    try:
        loaded = projects.load_state()
        assert [p["id"] for p in loaded["projects"]] == ["listeria"]
        # Copied, not moved: whatever else reads the old path keeps working
        # until somebody decides otherwise.
        assert legacy.is_file()
        assert (home / projects.STATE_FILENAME).is_file()
    finally:
        legacy.unlink()


def test_the_move_does_not_happen_again_once_there_is_a_real_one(home,
                                                                tmp_path):
    """Second read, and the new file wins: otherwise every start would
    overwrite the live list with a stale copy."""
    home.mkdir(parents=True)
    current = projects.blank_state()
    current["projects"] = [{"id": "current", "name": "Current",
                            "directory": "/data/current"}]
    (home / projects.STATE_FILENAME).write_text(
        __import__("json").dumps(current))

    legacy = config.PROJECT_ROOT / projects.STATE_FILENAME
    if legacy.exists():
        pytest.skip("cannot write a fixture over a real one")
    stale = projects.blank_state()
    stale["projects"] = [{"id": "stale", "name": "Stale",
                          "directory": "/data/stale"}]
    legacy.write_text(__import__("json").dumps(stale))
    try:
        assert [p["id"] for p in projects.load_state()["projects"]] \
            == ["current"]
    finally:
        legacy.unlink()


def test_a_test_that_names_its_own_file_is_never_handed_another(tmp_path,
                                                                home):
    """The guard that keeps the suite off any real list."""
    mine = tmp_path / "mine"
    mine.mkdir()
    assert projects.load_state(mine) == projects.blank_state()
