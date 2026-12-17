"""The Phase 1 exit gate: create, rename, duplicate, export, and the rest.

These drive the real ASGI app over httpx. No mocks of the registry: the
point is that the HTTP layer and `veda.projects` agree, and a mock of the
thing under test would prove only that the mock agrees with itself.
"""

import json
from pathlib import Path

import pytest


async def make_project(client, directory, name="A Project"):
    r = await client.post("/api/projects",
                          json={"name": name, "directory": str(directory)})
    assert r.status_code == 201, r.text
    return r.json()


# --- creating ---------------------------------------------------------------

async def test_health_reports_ok(client):
    r = await client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


async def test_create_a_project(client, project_dir):
    body = await make_project(client, project_dir)
    assert body["name"] == "A Project"
    assert Path(body["directory"]) == project_dir
    assert body["missing"] is False
    assert body["steps_done"] == 0


async def test_a_created_project_appears_in_the_list(client, project_dir):
    created = await make_project(client, project_dir)
    r = await client.get("/api/projects")
    assert [p["id"] for p in r.json()] == [created["id"]]


async def test_the_folder_is_made_if_its_parent_exists(client, tmp_path):
    target = tmp_path / "new_run"
    await make_project(client, target)
    assert target.is_dir()


async def test_a_missing_parent_is_refused_with_what_to_do_about_it(
        client, tmp_path):
    """One level, not `mkdir -p`, and that is on purpose.

    A typo in a long path would otherwise silently create a tree of empty
    folders in the wrong place, and the user would be looking for their data
    in the path they meant to type.
    """
    r = await client.post("/api/projects",
                          json={"name": "Typo",
                                "directory": str(tmp_path / "nope" / "deeper")})
    assert r.status_code == 400
    detail = r.json()["detail"]
    assert "Create the parent folder first" in detail


async def test_a_nameless_project_is_refused_in_words(client, project_dir):
    r = await client.post("/api/projects",
                          json={"name": "   ", "directory": str(project_dir)})
    assert r.status_code == 422 or r.status_code == 400


async def test_a_folder_with_existing_output_is_adopted_not_refused(
        client, project_dir):
    """How an analysis run before this version, or copied in, gets a project."""
    (project_dir / "peptide.fasta").write_text(">SYNTH1\nMKTAYIAKQR\n")
    body = await make_project(client, project_dir)
    assert body["id"]


# --- the missing-directory state --------------------------------------------

async def test_a_project_whose_folder_vanished_is_missing_not_absent(
        client, tmp_path):
    """An unplugged drive is not a project that does not exist.

    If this 404s, a user whose share is unmounted is told their work is
    gone. It is a normal state with its own affordance -- Locate.
    """
    directory = tmp_path / "removable" / "run"
    directory.mkdir(parents=True)
    (directory / "peptide.fasta").write_text(">S\nMKTAYIAKQR\n")
    created = await make_project(client, directory)

    import shutil
    shutil.rmtree(tmp_path / "removable")

    r = await client.get(f"/api/projects/{created['id']}")
    assert r.status_code == 200
    assert r.json()["missing"] is True


async def test_relocate_fixes_a_missing_project(client, tmp_path):
    first = tmp_path / "before" / "run"
    first.mkdir(parents=True)
    (first / "peptide.fasta").write_text(">S\nMKTAYIAKQR\n")
    created = await make_project(client, first)

    moved = tmp_path / "after" / "run"
    moved.parent.mkdir(parents=True)
    first.rename(moved)

    r = await client.get(f"/api/projects/{created['id']}")
    assert r.json()["missing"] is True

    r = await client.post(f"/api/projects/{created['id']}/relocate",
                          json={"directory": str(moved)})
    assert r.status_code == 200, r.text
    assert r.json()["missing"] is False
    assert Path(r.json()["directory"]) == moved


async def test_an_unknown_project_is_a_404_naming_the_id(client):
    r = await client.get("/api/projects/nope")
    assert r.status_code == 404
    assert "nope" in r.json()["detail"]


# --- renaming, notes, flags --------------------------------------------------

async def test_rename(client, project_dir):
    created = await make_project(client, project_dir)
    r = await client.patch(f"/api/projects/{created['id']}/name",
                           json={"name": "Renamed"})
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "Renamed"


async def test_a_note_survives_a_round_trip(client, project_dir):
    created = await make_project(client, project_dir)
    note = "Ran with the 9-mer window on purpose."
    await client.patch(f"/api/projects/{created['id']}/note",
                       json={"note": note})
    r = await client.get(f"/api/projects/{created['id']}")
    assert r.json()["note"] == note


async def test_archiving_hides_it_from_the_default_list(client, project_dir):
    created = await make_project(client, project_dir)
    await client.patch(f"/api/projects/{created['id']}/archived",
                       json={"archived": True})
    assert (await client.get("/api/projects")).json() == []
    shown = (await client.get("/api/projects",
                              params={"include_archived": True})).json()
    assert [p["id"] for p in shown] == [created["id"]]


async def test_marking_finished(client, project_dir):
    created = await make_project(client, project_dir)
    r = await client.patch(f"/api/projects/{created['id']}/finished",
                           json={"finished": True})
    assert r.json()["finished"] is True


# --- duplicating -------------------------------------------------------------

async def test_duplicate_makes_a_second_project(client, project_dir, tmp_path):
    created = await make_project(client, project_dir)
    target = tmp_path / "copy"
    r = await client.post(f"/api/projects/{created['id']}/duplicate",
                          json={"new_name": "Copy", "directory": str(target)})
    assert r.status_code == 201, r.text
    assert r.json()["id"] != created["id"]
    assert r.json()["name"] == "Copy"

    listed = (await client.get("/api/projects")).json()
    assert len(listed) == 2


async def test_duplicate_without_copy_data_leaves_the_results_behind(
        client, project_dir, tmp_path):
    """The common case: rerun an analysis with one parameter changed."""
    (project_dir / "peptide.fasta").write_text(">S\nMKTAYIAKQR\n")
    created = await make_project(client, project_dir)
    target = tmp_path / "copy"
    r = await client.post(f"/api/projects/{created['id']}/duplicate",
                          json={"new_name": "Copy", "directory": str(target),
                                "copy_data": False})
    assert r.status_code == 201
    assert not (target / "peptide.fasta").exists()


# --- exporting ---------------------------------------------------------------

async def test_export_writes_a_zip(client, project_dir, tmp_path):
    (project_dir / "peptide.fasta").write_text(">S\nMKTAYIAKQR\n")
    created = await make_project(client, project_dir)
    dest = tmp_path / "exports"
    dest.mkdir()
    r = await client.post(f"/api/projects/{created['id']}/export",
                          json={"dest_dir": str(dest), "mode": "results"})
    assert r.status_code == 200, r.text
    out = Path(r.json()["path"])
    assert out.exists() and out.suffix == ".zip"
    assert r.json()["size_bytes"] > 0


# --- deleting -----------------------------------------------------------------

async def test_delete_forgets_but_keeps_the_folder_by_default(
        client, project_dir):
    created = await make_project(client, project_dir)
    r = await client.delete(f"/api/projects/{created['id']}")
    assert r.status_code == 204
    assert (await client.get("/api/projects")).json() == []
    assert project_dir.is_dir(), "deleting the registry entry deleted data"


async def test_delete_with_delete_files_removes_a_real_project_folder(
        client, project_dir):
    (project_dir / "peptide.fasta").write_text(">SYNTH1\nMKTAYIAKQR\n")
    created = await make_project(client, project_dir)
    r = await client.delete(f"/api/projects/{created['id']}",
                            params={"delete_files": True})
    assert r.status_code == 204
    assert not project_dir.exists()


async def test_delete_files_refuses_a_folder_that_is_not_a_project(
        client, project_dir):
    """The guard against deleting somebody's home directory.

    A project can be pointed at any folder, including one chosen by mistake.
    Refusing to recursively delete anything that holds no pipeline output is
    the difference between losing a run and losing everything else in that
    folder.
    """
    created = await make_project(client, project_dir)
    (project_dir / "something_else_entirely.txt").write_text("not ours")
    r = await client.delete(f"/api/projects/{created['id']}",
                            params={"delete_files": True})
    assert r.status_code == 400
    assert "Refusing to delete" in r.json()["detail"]
    assert project_dir.is_dir()
    assert (project_dir / "something_else_entirely.txt").exists()


# --- steps and locks ----------------------------------------------------------

async def test_steps_come_back_in_sidebar_order(client, project_dir):
    created = await make_project(client, project_dir)
    r = await client.get(f"/api/projects/{created['id']}/steps")
    labels = [s["label"] for s in r.json()]
    assert labels[0].startswith("1.")
    assert len(labels) == 14
    assert all(s["status"] in ("done", "running", "active", "pending",
                              "view")
               for s in r.json())


async def test_a_running_step_is_not_reported_as_next_to_run(
        client, app, project_dir):
    """The sidebar said "next to run" about a step that was running.

    `statuses_for` reads the folder, and a DeepTMHMM run holds the machine
    for the better part of an hour while leaving the folder looking
    exactly like a step nobody has started. Away from that step's own
    page, there was nothing anywhere saying a run was going.
    """
    import types

    created = await make_project(client, project_dir)
    manager = app.state.jobs
    handle = types.SimpleNamespace(project_id=created["id"],
                                   step_key="deeptmhmm")
    manager._jobs[(created["id"], "deeptmhmm")] = handle
    try:
        body = (await client.get(
            f"/api/projects/{created['id']}/steps")).json()
    finally:
        manager._jobs.pop((created["id"], "deeptmhmm"), None)

    by_label = {s["label"]: s["status"] for s in body}
    assert by_label["6. DeepTMHMM"] == "running"
    # And nothing else moved: the disk reading still answers for the rest.
    assert by_label["1. Upload & Filter"] == "active"


async def test_another_project_s_run_does_not_light_up_this_one(
        client, app, project_dir):
    """`active_jobs` is asked for this project. A sidebar that showed any
    machine-wide run would be wrong in every other tab."""
    import types

    created = await make_project(client, project_dir)
    manager = app.state.jobs
    manager._jobs[("somewhere-else", "deeptmhmm")] = types.SimpleNamespace(
        project_id="somewhere-else", step_key="deeptmhmm")
    try:
        body = (await client.get(
            f"/api/projects/{created['id']}/steps")).json()
    finally:
        manager._jobs.pop(("somewhere-else", "deeptmhmm"), None)

    by_label = {s["label"]: s["status"] for s in body}
    assert by_label["6. DeepTMHMM"] != "running"


async def test_a_second_session_is_told_the_project_is_held(
        client, project_dir):
    """Two tabs are two sessions. The second must be told, not corrupt it."""
    created = await make_project(client, project_dir)
    await client.post(f"/api/projects/{created['id']}/lock",
                      headers={"X-VEDA-Session-Id": "tab-one"})

    mine = await client.get(f"/api/projects/{created['id']}",
                            headers={"X-VEDA-Session-Id": "tab-one"})
    assert mine.json()["held_elsewhere"] is False

    theirs = await client.get(f"/api/projects/{created['id']}",
                              headers={"X-VEDA-Session-Id": "tab-two"})
    assert theirs.json()["held_elsewhere"] is True


async def test_releasing_a_lock_frees_it(client, project_dir):
    created = await make_project(client, project_dir)
    await client.post(f"/api/projects/{created['id']}/lock",
                      headers={"X-VEDA-Session-Id": "tab-one"})
    await client.delete(f"/api/projects/{created['id']}/lock",
                        headers={"X-VEDA-Session-Id": "tab-one"})
    theirs = await client.get(f"/api/projects/{created['id']}",
                              headers={"X-VEDA-Session-Id": "tab-two"})
    assert theirs.json()["held_elsewhere"] is False


async def test_search_matches_by_name(client, tmp_path):
    for name in ("Listeria run", "Tau run", "Hela"):
        d = tmp_path / name.replace(" ", "_")
        d.mkdir()
        await make_project(client, d, name=name)
    r = await client.get("/api/projects", params={"q": "run"})
    found = {p["name"] for p in r.json()}
    assert found == {"Listeria run", "Tau run"}
