"""The project registry: ids, the state file, notes, search, export, disk.

`backend/projects.py` is the module the migration splits in two — lines up
to the session-glue marker move across untouched, the Streamlit glue below
it is thrown away. These tests cover the part that moves.

Every call here passes `app_dir`. The registry functions default it to None,
which resolves to the real `~/.veda` state file: a test that omits it does
not fail, it silently overwrites the user's own project list.
"""

import json
import os
import zipfile
from pathlib import Path

import pytest

from backend import projects


# --- ids --------------------------------------------------------------------

@pytest.mark.parametrize("label, expected", [
    ("TA_tau screen", "ta-tau-screen"),
    ("Café run", "cafe-run"),
    ("  spaces   everywhere  ", "spaces-everywhere"),
    ("Listeria/round 2", "listeria-round-2"),
    ("", "project"),
    ("...", "project"),
])
def test_slugify(label, expected):
    assert projects.slugify(label) == expected


def test_slugify_drops_untransliterable_without_leaving_gaps():
    # The Greek letter has no honest ASCII form, so it goes; the separators
    # around it must not leave "alpha--run".
    assert projects.slugify("alpha α run") == "alpha-run"


def test_slugify_fallback_is_configurable():
    assert projects.slugify("", fallback="") == ""


# --- the state file ---------------------------------------------------------

def test_create_then_reload(app_dir, tmp_path):
    state = projects.load_state(app_dir)
    rec, adopted = projects.create(state, "Tau screen", tmp_path / "tau",
                                   app_dir=app_dir)

    assert rec["id"] == "tau-screen"
    assert adopted is False
    assert Path(rec["directory"]).is_dir()

    # It survives a round trip through the file, not just the dict.
    again = projects.load_state(app_dir)
    assert [r["id"] for r in again["projects"]] == ["tau-screen"]


def test_two_projects_cannot_share_a_directory(app_dir, tmp_path):
    state = projects.load_state(app_dir)
    projects.create(state, "First", tmp_path / "shared", app_dir=app_dir)
    with pytest.raises(projects.ProjectError):
        projects.create(state, "Second", tmp_path / "shared", app_dir=app_dir)


def test_duplicate_names_get_distinct_ids(app_dir, tmp_path):
    state = projects.load_state(app_dir)
    a, _ = projects.create(state, "Run", tmp_path / "a", app_dir=app_dir)
    b, _ = projects.create(state, "Run", tmp_path / "b", app_dir=app_dir)
    assert a["id"] != b["id"]


def test_unnamed_project_is_refused(app_dir, tmp_path):
    state = projects.load_state(app_dir)
    with pytest.raises(projects.ProjectError):
        projects.create(state, "   ", tmp_path / "x", app_dir=app_dir)


# --- notes ------------------------------------------------------------------

def test_set_note_round_trips_and_trims(app_dir, tmp_path):
    state = projects.load_state(app_dir)
    rec, _ = projects.create(state, "Run", tmp_path / "r", app_dir=app_dir)

    projects.set_note(state, rec["id"], "  second replicate  ", app_dir=app_dir)
    assert projects.load_state(app_dir)["projects"][0]["note"] == "second replicate"


def test_note_is_capped(app_dir, tmp_path):
    state = projects.load_state(app_dir)
    rec, _ = projects.create(state, "Run", tmp_path / "r", app_dir=app_dir)
    projects.set_note(state, rec["id"], "x" * 5000, app_dir=app_dir)
    assert len(projects.load_state(app_dir)["projects"][0]["note"]) <= 2000


# --- search -----------------------------------------------------------------

@pytest.fixture
def three_records():
    return [
        {"id": "tau-screen", "name": "TA_tau screen",
         "directory": "/data/tau", "note": "second replicate"},
        {"id": "listeria", "name": "Listeria round 2",
         "directory": "/media/disk/lismo", "note": ""},
        {"id": "hela", "name": "Hela MHC I",
         "directory": "/data/hela", "note": "proposal figures"},
    ]


def test_search_matches_name_directory_and_note(three_records):
    by_name = projects.search(three_records, "listeria")
    assert [r["id"] for r in by_name] == ["listeria"]

    by_dir = projects.search(three_records, "media")
    assert [r["id"] for r in by_dir] == ["listeria"]

    by_note = projects.search(three_records, "replicate")
    assert [r["id"] for r in by_note] == ["tau-screen"]


def test_search_requires_every_word_in_any_order(three_records):
    assert [r["id"] for r in projects.search(three_records, "tau screen")] \
        == ["tau-screen"]
    assert [r["id"] for r in projects.search(three_records, "screen tau")] \
        == ["tau-screen"]
    assert projects.search(three_records, "tau listeria") == []


def test_empty_query_returns_everything(three_records):
    assert projects.search(three_records, "") == three_records
    assert projects.search(three_records, "   ") == three_records


# --- disk space -------------------------------------------------------------

def test_space_info_shape():
    info = projects.space_info(Path.home())
    assert info["total"] > 0
    assert 0 <= info["used_pct"] <= 100
    assert info["free"] + info["used"] <= info["total"] + 1
    assert info["mount"]
    assert isinstance(info["low"], bool)


def test_space_info_label_names_somewhere_findable():
    """On a single-partition machine the mount is "/", which tells the user
    nothing about where their data would go, so the label falls back to the
    first two components of the path instead."""
    info = projects.space_info(Path.home())
    assert info["label"].startswith("/")
    if info["mount"] == "/":
        assert info["label"] != "/" or str(Path.home()).count("/") < 2


def test_mount_point_walks_up_to_an_existing_mount(tmp_path):
    deep = tmp_path / "a" / "b" / "c"
    deep.mkdir(parents=True)
    mount = projects.mount_point(deep)
    assert os.path.ismount(mount)


def test_space_info_of_a_path_that_does_not_exist_yet(tmp_path):
    """The picker asks for the space at a folder the user has not created."""
    info = projects.space_info(tmp_path / "not" / "yet" / "made")
    assert info["total"] > 0


# --- folder listing ---------------------------------------------------------

def test_subdirectories_lists_only_directories(tmp_path):
    (tmp_path / "alpha").mkdir()
    (tmp_path / "beta").mkdir()
    (tmp_path / ".hidden").mkdir()
    (tmp_path / "a-file.txt").write_text("x")

    kids, problem = projects.subdirectories(tmp_path)
    assert problem is None                     # None, not "", when all is well
    assert [p.name for p in kids] == ["alpha", "beta"]


def test_subdirectories_reports_rather_than_raises(tmp_path):
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o000)
    try:
        kids, problem = projects.subdirectories(locked)
        # Running as root defeats the permission bit, so assert only the
        # contract that holds either way: a message instead of an exception.
        assert kids == [] or problem is None
        if kids == []:
            assert "permission" in (problem or "").lower()
    finally:
        locked.chmod(0o755)


def test_quick_locations_are_real_directories():
    for label, path in projects.quick_locations():
        assert label
        assert Path(path).is_dir()


# --- export -----------------------------------------------------------------

@pytest.fixture
def exportable(tmp_path):
    root = tmp_path / "run"
    (root / "results").mkdir(parents=True)
    (root / "figures").mkdir(parents=True)
    (root / "netmhcpan").mkdir(parents=True)
    (root / "results" / "02_netmhcpan.csv").write_text("a,b\n1,2\n")
    (root / "figures" / "fig1.png").write_bytes(b"\x89PNG not really")
    (root / "project_config.json").write_text("{}")
    (root / "netmhcpan" / "netmhc_out.txt").write_text("raw" * 100)
    (root / "netmhcpan" / "huge.tmp").write_text("scratch")
    return root


def test_export_contents_results_mode_is_a_subset_of_all(exportable):
    few, few_bytes = projects.export_contents(exportable, mode="results")
    many, many_bytes = projects.export_contents(exportable, mode="all")

    names = {p.name for p, _ in few} if few and isinstance(few[0], tuple) \
        else {Path(p).name for p in few}
    assert "02_netmhcpan.csv" in names
    assert "huge.tmp" not in names
    assert len(few) < len(many)
    assert few_bytes < many_bytes


def test_export_zip_writes_a_real_archive(app_dir, exportable, tmp_path):
    state = projects.load_state(app_dir)
    rec, _ = projects.create(state, "Run", exportable, app_dir=app_dir)

    dest = tmp_path / "out"
    dest.mkdir()
    path, n_files, total = projects.export_zip(
        state, rec["id"], dest, mode="results", app_dir=app_dir)

    assert Path(path).exists()
    assert n_files > 0
    assert total > 0
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        assert any(n.endswith("veda-export.json") for n in names)
        assert any(n.endswith("02_netmhcpan.csv") for n in names)
        assert z.testzip() is None


def test_export_leaves_no_part_file(app_dir, exportable, tmp_path):
    """The zip is written to <name>.part and renamed, so a crash mid-write
    cannot leave something that looks like a finished export."""
    state = projects.load_state(app_dir)
    rec, _ = projects.create(state, "Run", exportable, app_dir=app_dir)
    dest = tmp_path / "out"
    dest.mkdir()
    projects.export_zip(state, rec["id"], dest, app_dir=app_dir)
    assert list(dest.glob("*.part")) == []


def test_looks_like_project_guards_deletion(tmp_path, exportable):
    assert projects.looks_like_project(exportable) is True
    empty = tmp_path / "somebodys-home"
    empty.mkdir()
    assert projects.looks_like_project(empty) is False


# --- how long a run took -----------------------------------------------------

def test_a_short_run_stays_in_seconds():
    assert projects.human_time("12.5") == "12.5 s"
    assert projects.human_time("9.0") == "9 s"
    assert projects.human_time(0) == "0 s"


def test_a_run_of_minutes_reads_as_minutes():
    assert projects.human_time("300.0") == "5 min 00 s (300 s)"
    assert projects.human_time("3599") == "59 min 59 s (3599 s)"


def test_a_long_run_reads_as_hours():
    """9000.0 seconds is the figure that prompted this."""
    assert projects.human_time("9000.0") == "2 h 30 min (9000 s)"
    assert projects.human_time(6240) == "1 h 44 min (6240 s)"


def test_the_exact_seconds_are_kept_for_anything_over_a_minute():
    """A runtime is sometimes a measurement to quote, not just a progress note."""
    assert "(6240 s)" in projects.human_time(6240)
    assert "(" not in projects.human_time(45)


def test_the_boundary_between_the_two_forms():
    assert projects.human_time(59.9) == "59.9 s"
    assert projects.human_time(60) == "1 min 00 s (60 s)"


def test_anything_that_is_not_a_duration_comes_back_as_it_was():
    """The step pages pass "N/A" when the status file carries no time."""
    assert projects.human_time("N/A") == "N/A"
    assert projects.human_time("") == ""
    assert projects.human_time(None) == "None"
    assert projects.human_time(float("nan")) == "nan"
    assert projects.human_time(float("inf")) == "inf"
    assert projects.human_time(-5) == "-5"
