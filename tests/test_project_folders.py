"""Where a project's folder comes from: VEDA, not the user.

Creating a project used to start with a folder browser. A biologist opening
VEDA for the first time was asked, before anything else, to decide where on
a lab machine several gigabytes of tool output should live -- and the
question arrives before they have any idea how much output there will be, or
that `netmhcpan/` will hold four hundred thousand batch files. So VEDA makes
the folder: `<data root>/projects/<slug>/`, laid out with the `results/` and
`figures/` directories the app writes into, named after the project.

Choosing a folder is still there and still matters. It is how an analysis run
before this version gets adopted, and how a project is put on a second disk
or a lab share. What changed is which one is the default.

THE DATA ROOT IS `data/` IN THIS CHECKOUT, the same place the Streamlit tree
keeps runs. That is the owner's decision and these tests pin it, including
the thing it depends on: `data/` is gitignored, and that line is the only
thing keeping gigabytes of run output out of the repository. The two are one
decision and a test that checked only the path would let the other half go.

`$VEDA_DATA_DIR` moves the root, which is the answer for an installed copy
in site-packages and for a machine that keeps research data on another disk.
There is no silent fallback when the tree cannot be written to: `create`
refuses, naming the folder and the variable, because data landing somewhere
other than where the page said it would is worse than a refusal.
"""

import json
import subprocess
from pathlib import Path

import pytest

from veda import config, projects


async def create(client, name="Listeria surface proteins", **body):
    r = await client.post("/api/projects", json={"name": name, **body})
    assert r.status_code == 201, r.text
    return r.json()


# --- where the root is -------------------------------------------------------

def test_the_data_root_follows_the_environment(tmp_path, monkeypatch):
    """One setting for a lab machine that keeps research data on a share."""
    monkeypatch.setenv("VEDA_DATA_DIR", str(tmp_path / "elsewhere"))
    assert config.data_root() == tmp_path / "elsewhere"
    assert config.projects_root() == tmp_path / "elsewhere" / "projects"


def test_the_data_root_is_data_in_this_checkout(monkeypatch):
    """Where runs go by default, and it is in the tree on purpose."""
    monkeypatch.delenv("VEDA_DATA_DIR", raising=False)
    assert config.data_root() == config.PROJECT_ROOT / "data"
    assert config.projects_root() == config.PROJECT_ROOT / "data" / "projects"


def test_the_data_directory_is_kept_out_of_the_repository(monkeypatch):
    """The other half of that decision, and the half that is easy to lose.

    Run output lives inside the checkout now, so the gitignore line is what
    stands between this repository and somebody committing a project folder
    -- 17.6 MB of SQLite index, four hundred thousand NetMHC batch files,
    and in a real run, unpublished research data.

    Asked of git rather than of the file's text, so a line that is present
    but overridden further down still fails.
    """
    monkeypatch.delenv("VEDA_DATA_DIR", raising=False)
    root = config.data_root()

    def ignored(path):
        done = subprocess.run(["git", "check-ignore", "-q", str(path)],
                              cwd=config.PROJECT_ROOT, capture_output=True)
        if done.returncode > 1:
            pytest.skip(f"git cannot answer here: "
                        f"{done.stderr.decode().strip()}")
        return done.returncode == 0

    # The directory itself, with the trailing slash, because that is the one
    # form only the `data/` rule answers. Without it this passes on the
    # unrelated `projects/` line further down and would not notice `data/`
    # being removed -- which is exactly the mistake this test is here to
    # catch, and which it made on the first attempt.
    assert ignored(f"{root}/"), (
        f"{root}/ is not ignored by git. It is where VEDA makes project "
        "folders; a run left in there must never be committable.")
    assert ignored(root / "projects" / "listeria" / "results" / "02.csv")


def test_nothing_is_created_just_by_asking_where_it_would_go(data_root):
    """`data_root()` and `projects_root()` are pure.

    The create page previews the path on every keystroke. A function that
    made the directory would leave a folder named after everything somebody
    half-typed.
    """
    config.data_root()
    config.projects_root()
    assert not data_root.exists()


# --- making the folder -------------------------------------------------------

async def test_a_project_needs_only_a_name(client, data_root):
    body = await create(client)
    made = Path(body["directory"])
    assert made == data_root / "projects" / "listeria-surface-proteins"
    assert made.is_dir()


async def test_the_folder_is_laid_out_before_anything_runs(client):
    """`results/` and `figures/` are made now, not on first use.

    A project folder VEDA created and then opened in a file manager should
    say what it is for.
    """
    made = Path((await create(client))["directory"])
    assert (made / "results").is_dir()
    assert (made / "figures").is_dir()


async def test_a_new_project_is_not_mistaken_for_one_with_results(client):
    """The folders are empty, and an empty folder is not progress.

    Worth pinning: `has_results` is derived by looking in the project
    directory, and a layout step that made it report a finished run would
    put a project straight into the state the home page draws as done.
    """
    body = await create(client)
    assert body["steps_done"] == 0
    assert body["has_results"] is False
    assert body["adopted"] is False


async def test_the_second_project_of_the_same_name_gets_its_own_folder(client):
    """Two runs writing into one folder is the bug a project exists to fix."""
    first = await create(client)
    second = await create(client)
    assert Path(first["directory"]).name == "listeria-surface-proteins"
    assert Path(second["directory"]).name == "listeria-surface-proteins-2"


async def test_an_empty_folder_left_behind_is_used_rather_than_skipped(
        client, data_root):
    """So a create that was cancelled leaves nothing to work around."""
    (data_root / "projects" / "listeria-surface-proteins").mkdir(parents=True)
    body = await create(client)
    assert Path(body["directory"]).name == "listeria-surface-proteins"


async def test_a_folder_with_anything_in_it_is_left_alone(client, data_root):
    """Including something VEDA did not put there.

    The name is derived from the project's name, so two people can arrive at
    the same one. Writing into whatever is already there would be writing
    into somebody else's results.
    """
    other = data_root / "projects" / "listeria-surface-proteins"
    other.mkdir(parents=True)
    (other / "notes.txt").write_text("not ours")
    body = await create(client)
    assert Path(body["directory"]).name == "listeria-surface-proteins-2"
    assert (other / "notes.txt").read_text() == "not ours"


async def test_the_whole_chain_is_made_not_just_one_level(client, data_root):
    """`<root>/projects/<slug>` where none of it exists yet.

    Deliberately different from a path the *user* typed, which gets one
    level only -- see `validate_directory`, and the test next door that
    pins it. A typo in a hand-typed path should not quietly build a tree of
    empty folders; a path VEDA chose is VEDA's to create.
    """
    assert not data_root.exists()
    made = Path((await create(client))["directory"])
    assert made.is_dir()
    assert made.parent == data_root / "projects"


async def test_a_typed_path_still_gets_one_level_only(client, tmp_path):
    r = await client.post("/api/projects",
                          json={"name": "Typo",
                                "directory": str(tmp_path / "no" / "deeper")})
    assert r.status_code == 400
    assert "Create the parent folder first" in r.json()["detail"]


# --- the preview the page draws ----------------------------------------------

async def test_the_preview_says_where_it_would_go(client, data_root):
    r = await client.get("/api/projects/default-directory",
                         params={"name": "Listeria surface proteins"})
    assert r.status_code == 200
    body = r.json()
    assert Path(body["directory"]) == (data_root / "projects"
                                       / "listeria-surface-proteins")
    assert Path(body["root"]) == data_root / "projects"
    assert body["name"] == "listeria-surface-proteins"


async def test_the_preview_creates_nothing(client, data_root):
    """It is called on every keystroke."""
    for name in ("L", "Li", "Lis", "List"):
        await client.get("/api/projects/default-directory",
                         params={"name": name})
    assert not data_root.exists()


async def test_the_preview_and_the_create_agree(client):
    """The one thing this endpoint has to get right.

    If the page promises a path and the server creates another, the page is
    lying about where the user's data went. Which is why the slug rule and
    the `-2` live on the server and the client asks.
    """
    promised = (await client.get("/api/projects/default-directory",
                                 params={"name": "Klebsiella OMPs"})).json()
    made = await create(client, name="Klebsiella OMPs")
    assert made["directory"] == promised["directory"]


async def test_the_preview_moves_on_once_the_folder_is_taken(client):
    made = await create(client)
    again = (await client.get("/api/projects/default-directory",
                              params={"name": "Listeria surface proteins"})
             ).json()
    assert again["directory"] != made["directory"]
    assert again["name"] == "listeria-surface-proteins-2"


async def test_an_empty_name_still_answers(client):
    """So the line can say where the project will go before anything is
    typed, rather than appearing when the first letter lands."""
    body = (await client.get("/api/projects/default-directory")).json()
    assert body["name"] == "project"


# --- choosing one instead ----------------------------------------------------

async def test_a_chosen_folder_is_used_as_given(client, project_dir):
    body = await create(client, directory=str(project_dir))
    assert Path(body["directory"]) == project_dir


async def test_a_chosen_folder_is_not_rearranged(client, project_dir):
    """VEDA lays out folders it made. A folder the user chose is theirs.

    It may be an existing analysis being adopted, or a directory with other
    things in it. Adding directories to it uninvited is how the folder they
    pointed at stops looking like the folder they pointed at --
    `tests/test_api_figures.py` holds the other end of this, where a refused
    upload must not leave a `figures/` behind.
    """
    await create(client, directory=str(project_dir))
    assert sorted(p.name for p in project_dir.iterdir()) == []


async def test_a_folder_with_output_in_it_is_still_adopted(client, project_dir):
    (project_dir / "peptide.fasta").write_text(">SYNTH1\nMKTAYIAKQR\n")
    body = await create(client, directory=str(project_dir))
    assert body["adopted"] is True


# --- the stamp, and what it is for -------------------------------------------

async def test_a_folder_veda_made_says_which_project_it_is_for(client):
    made = Path((await create(client))["directory"])
    stamp = json.loads((made / projects.STAMP_FILENAME).read_text())
    assert stamp["veda_project"] is True
    assert stamp["name"] == "Listeria surface proteins"
    assert stamp["id"] == "listeria-surface-proteins"


async def test_a_project_veda_made_can_be_deleted_with_its_folder(client):
    """The regression the stamp exists for.

    Deleting a project's files is guarded by `looks_like_project`, which
    answers by looking for pipeline output. A project created and then
    abandoned before anything ran had none -- so it did not look like a
    project, and the refusal told the user to go and delete the folder
    themselves. That was defensible while they chose the folder. It stopped
    being defensible the moment VEDA chose it, because the answer became
    "delete it yourself" about a path they never typed.
    """
    body = await create(client)
    made = Path(body["directory"])
    r = await client.delete(f"/api/projects/{body['id']}",
                            params={"delete_files": "true"})
    assert r.status_code == 204, r.text
    assert not made.exists()


async def test_a_folder_the_user_chose_is_still_guarded(client, project_dir):
    """The other side of it: no stamp, no output, no deletion.

    This is the case the guard was written for. A project pointed at a
    folder that turns out to hold nothing of VEDA's must not be the way to
    delete that folder.
    """
    body = await create(client, directory=str(project_dir))
    r = await client.delete(f"/api/projects/{body['id']}",
                            params={"delete_files": "true"})
    assert r.status_code == 400
    assert "does not look like a VEDA project folder" in r.json()["detail"]
    assert project_dir.is_dir()


def test_a_stamp_that_cannot_be_written_does_not_cost_the_project(tmp_path):
    """Best-effort on purpose: the stamp is a hint, not the project."""
    assert projects.write_stamp(tmp_path / "not-there", {"id": "x"}) is False


# --- duplicating -------------------------------------------------------------

async def test_a_duplicate_gets_a_folder_made_for_it_too(client, data_root):
    first = await create(client)
    r = await client.post(f"/api/projects/{first['id']}/duplicate",
                          json={"new_name": "Listeria rerun"})
    assert r.status_code == 201, r.text
    assert Path(r.json()["directory"]) == (data_root / "projects"
                                           / "listeria-rerun")


async def test_a_duplicate_does_not_inherit_the_original_s_stamp(client):
    """A copied stamp would leave the new folder naming the old project.

    Which would then be a folder whose note says it belongs to a project
    that is still using a different folder -- and `looks_like_project`
    would be answering about the wrong one.
    """
    first = await create(client)
    (Path(first["directory"]) / "peptide.fasta").write_text(">S1\nMKTAYIAKQR\n")
    r = await client.post(f"/api/projects/{first['id']}/duplicate",
                          json={"new_name": "Listeria rerun",
                                "copy_data": True})
    assert r.status_code == 201, r.text
    copy = Path(r.json()["directory"])
    stamp = json.loads((copy / projects.STAMP_FILENAME).read_text())
    assert stamp["name"] == "Listeria rerun"
    assert stamp["id"] != first["id"]


async def test_an_export_leaves_the_stamp_behind(client, tmp_path):
    """It names an id in *this* machine's registry, like the lock file."""
    import zipfile

    body = await create(client)
    (Path(body["directory"]) / "results" / "02_netmhcpan.csv").write_text(
        "peptide,allele\nMKTAYIAKQR,HLA-A*02:01\n")
    r = await client.post(f"/api/projects/{body['id']}/export",
                          json={"dest_dir": str(tmp_path / "out"),
                                "mode": "results"})
    assert r.status_code == 200, r.text
    with zipfile.ZipFile(r.json()["path"]) as z:
        names = z.namelist()
    assert not any(projects.STAMP_FILENAME in n for n in names), names


# --- finding it again --------------------------------------------------------

async def test_the_folder_browser_offers_the_projects_folder(client, data_root):
    """The one place a user cannot be expected to know.

    Somebody who chose their own folder for one project still has to be
    able to find where the rest went.
    """
    before = (await client.get("/api/fs/quick-locations")).json()
    # Both assertions carry the list they read. The rest of this endpoint's
    # answer is the machine's own mount table, which changes under a test
    # run -- a share mounted or dropped between two requests is a normal
    # Tuesday on the machine this is developed on. This one failed once,
    # unreproducibly, and a bare `assert not any(...)` said nothing at all
    # about which of the two branches had gone wrong or what was in the
    # list at the time. If it ever happens again, the log will say.
    assert not any(q["label"] == "VEDA projects" for q in before), before

    await create(client)
    after = (await client.get("/api/fs/quick-locations")).json()
    assert after[0] == {"label": "VEDA projects",
                        "path": str(data_root / "projects"),
                        "kind": "folder"}, after


async def test_the_shortcut_list_reads_the_mount_table_once(client,
                                                            monkeypatch):
    """Not once per shortcut.

    `remote_mount_for` reads the mount table when it is not given one, and
    it was called for every entry in the list: twelve scans for one
    request on the development machine. Each scan lists the GVFS
    directory, which for a live SFTP share is a network round trip -- 219
    ms cold for the twelve against 0.1 ms for one warm -- and for a share
    that is mounted but not answering it is twelve FUSE timeouts in a row
    instead of one.
    """
    from veda import projects as projects_mod

    real = projects_mod.remote_mounts
    scans = []

    def counted():
        scans.append(1)
        return real()

    monkeypatch.setattr(projects_mod, "remote_mounts", counted)
    r = await client.get("/api/fs/quick-locations")
    assert r.status_code == 200, r.text
    # One for `quick_locations`'s own listing, one for the endpoint's
    # lookups. Not one per entry.
    assert len(scans) <= 2, f"{len(scans)} scans for {len(r.json())} entries"


async def test_a_mounted_share_is_still_marked_remote(client, monkeypatch,
                                                      tmp_path):
    """The point of the scan, kept while the number of scans comes down.

    A shortcut on another machine is drawn differently, and warned about
    before a run is pointed at it: the pipeline is thousands of small
    writes, and over a dropped link that is fatal to the run.
    """
    from veda import projects as projects_mod

    share = tmp_path / "share"
    (share / "data").mkdir(parents=True)
    monkeypatch.setattr(projects_mod, "remote_mounts",
                        lambda: [("SFTP elsewhere", share)])
    monkeypatch.setattr(projects_mod, "quick_locations",
                        lambda extra=(): [("data", share / "data")])
    body = (await client.get("/api/fs/quick-locations")).json()
    assert [(q["label"], q["kind"]) for q in body] == [("data", "remote")]


async def test_a_project_folder_is_recognised_when_browsed_to(client,
                                                              data_root):
    """`is_project` on the entry, which is what the picker marks.

    Without the stamp a folder VEDA made and nothing has run in yet looks
    like any other empty directory, and somebody browsing for a folder to
    adopt would be offered their own project as a blank one.
    """
    made = Path((await create(client))["directory"])
    listing = (await client.get("/api/fs/browse",
                                params={"path": str(data_root / "projects")})
               ).json()
    entry = next(e for e in listing["entries"] if e["path"] == str(made))
    assert entry["is_project"] is True


# --- the unit underneath -----------------------------------------------------

@pytest.mark.parametrize("name,slug", [
    ("Listeria surface proteins", "listeria-surface-proteins"),
    ("Café study", "cafe-study"),
    ("  spaces  ", "spaces"),
    ("!!!", "project"),
    ("", "project"),
])
def test_the_folder_name_reads_like_the_project_name(tmp_path, name, slug):
    state = projects.blank_state()
    assert projects.default_project_dir(state, name, tmp_path).name == slug


def test_a_folder_another_project_already_uses_is_taken(tmp_path):
    """Even when it is not on disk yet.

    A project whose drive is unplugged still owns its folder. Handing the
    path to a second project because nothing is currently mounted there is
    how two projects come to share a directory.
    """
    state = projects.blank_state()
    state["projects"] = [{"id": "a", "name": "A",
                          "directory": str(tmp_path / "listeria")}]
    assert projects.default_project_dir(
        state, "Listeria", tmp_path).name == "listeria-2"


def test_the_search_for_a_free_name_gives_up_rather_than_spinning(tmp_path):
    state = projects.blank_state()
    state["projects"] = [
        {"id": f"p{n}", "name": "x",
         "directory": str(tmp_path / ("listeria" if n == 1 else f"listeria-{n}"))}
        for n in range(1, 502)
    ]
    with pytest.raises(projects.ProjectError) as exc:
        projects.default_project_dir(state, "Listeria", tmp_path)
    assert "different name" in str(exc.value)
