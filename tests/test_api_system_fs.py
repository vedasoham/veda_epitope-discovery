"""Telemetry, the folder browser, and the check Docker will fail without.

These run against the real machine on purpose. The container check in
particular is only worth anything if it reads the real `/proc/mounts` --
a fixture of a mount table proves the parser works, not that this machine
can run a container.
"""

from pathlib import Path

import pytest


# --- health and telemetry ----------------------------------------------------

async def test_health(client):
    r = await client.get("/api/health")
    body = r.json()
    assert body["status"] == "ok"
    assert body["pid"] > 0


async def test_resources_reports_the_real_machine(client):
    r = await client.get("/api/system/resources")
    assert r.status_code == 200
    body = r.json()
    assert 0 <= body["cpu_percent"] <= 100 * 64
    assert body["memory_total_bytes"] > 0
    assert 0 <= body["memory_percent"] <= 100
    assert body["sampled_at"] > 0


async def test_resources_carries_no_thresholds(client):
    """The client owns them. They are presentation, not measurement.

    Which percentage counts as "hot" differs per metric -- 70/90 for CPU
    but 50/75 for VEDA's own share -- and belongs with the component that
    colours the bar.
    """
    body = (await client.get("/api/system/resources")).json()
    assert not any("warn" in k or "hot" in k or "threshold" in k
                   for k in body)


async def test_resources_includes_disk_when_asked(client, tmp_path):
    r = await client.get("/api/system/resources", params={"path": str(tmp_path)})
    disk = r.json()["disk"]
    assert disk["total_bytes"] > 0
    assert disk["free_bytes"] >= 0
    assert disk["path"] == str(tmp_path)


async def test_process_percent_is_vedas_own_share(client):
    """The number the monitor actually wants: is the app the thing using it."""
    body = (await client.get("/api/system/resources")).json()
    assert body["process_memory_bytes"] > 0
    assert 0 <= body["process_percent"] <= 100


async def test_docker_status_answers_without_docker_installed(client):
    """The probe must not raise where Docker is absent -- that is a normal
    machine, and Step 7 has a non-container route."""
    r = await client.get("/api/system/docker")
    assert r.status_code == 200
    body = r.json()
    assert isinstance(body["daemon_reachable"], bool)
    assert body["needs_sudo"] is not body["daemon_reachable"]


# --- the folder browser -------------------------------------------------------

async def test_browse_lists_only_folders(client, browsable):
    """A project is a folder, so files are never offered.

    Listing them would also make a results directory unusable: a finished
    NetMHC run leaves tens of thousands of batch files in one place.
    """
    (browsable / "a_folder").mkdir()
    (browsable / "b_folder").mkdir()
    (browsable / "a_file.txt").write_text("x")
    r = await client.get("/api/fs/browse", params={"path": str(browsable)})
    names = [e["name"] for e in r.json()["entries"]]
    assert names == ["a_folder", "b_folder"]


async def test_browse_hides_dotfolders(client, browsable):
    (browsable / ".hidden").mkdir()
    (browsable / "shown").mkdir()
    r = await client.get("/api/fs/browse", params={"path": str(browsable)})
    assert [e["name"] for e in r.json()["entries"]] == ["shown"]


async def test_browse_marks_folders_that_are_already_projects(
        client, browsable):
    """So the picker can say "this one already has results in it"."""
    plain = browsable / "plain"
    plain.mkdir()
    existing = browsable / "existing"
    existing.mkdir()
    (existing / "peptide.fasta").write_text(">S\nMKTAYIAKQR\n")

    r = await client.get("/api/fs/browse", params={"path": str(browsable)})
    by_name = {e["name"]: e["is_project"] for e in r.json()["entries"]}
    assert by_name["existing"] is True
    assert by_name["plain"] is False


async def test_browse_reports_free_space(client, tmp_path):
    r = await client.get("/api/fs/browse", params={"path": str(tmp_path)})
    space = r.json()["space"]
    assert space["total_bytes"] > 0
    assert space["free_bytes"] >= 0


async def test_browse_offers_a_parent_to_go_up_to(client, tmp_path):
    child = tmp_path / "child"
    child.mkdir()
    r = await client.get("/api/fs/browse", params={"path": str(child)})
    assert r.json()["parent"] == str(tmp_path)


async def test_browse_of_a_file_is_a_message_not_a_500(client, tmp_path):
    target = tmp_path / "a_file.txt"
    target.write_text("x")
    r = await client.get("/api/fs/browse", params={"path": str(target)})
    assert r.status_code == 400
    assert "not a folder" in r.json()["detail"]


async def test_quick_locations_include_home(client):
    r = await client.get("/api/fs/quick-locations")
    labels = [q["label"] for q in r.json()]
    assert "Home" in labels


# --- the container check ------------------------------------------------------

async def test_an_ordinary_folder_is_usable_by_docker(client, tmp_path):
    r = await client.get("/api/fs/container-check",
                         params={"path": str(tmp_path)})
    body = r.json()
    assert body["usable"] is True
    assert body["problem"] is None
    assert body["fstype"]


async def test_the_container_check_names_the_mount(client, tmp_path):
    body = (await client.get("/api/fs/container-check",
                             params={"path": str(tmp_path)})).json()
    assert body["mount"]


# --- validating a path --------------------------------------------------------

async def test_validate_accepts_a_good_folder(client, tmp_path):
    r = await client.post("/api/fs/validate", json={"path": str(tmp_path)})
    assert r.json()["ok"] is True


async def test_validate_refuses_a_relative_path_in_words(client):
    r = await client.post("/api/fs/validate", json={"path": "some/where"})
    body = r.json()
    assert body["ok"] is False
    assert "full path" in body["problem"]


async def test_validate_refuses_a_pasted_uri_with_the_reason(client):
    """People really do paste sftp:// out of a file manager's address bar."""
    r = await client.post("/api/fs/validate",
                          json={"path": "sftp://10.0.0.5/data/run"})
    body = r.json()
    assert body["ok"] is False
    assert body["problem"]


async def test_validate_refuses_a_file(client, tmp_path):
    target = tmp_path / "f.txt"
    target.write_text("x")
    r = await client.post("/api/fs/validate", json={"path": str(target)})
    assert r.json()["ok"] is False
    assert "not a folder" in r.json()["problem"]


async def test_space_reports_bytes_not_a_formatted_string(client, tmp_path):
    """Formatting is the client's job; the server has no business deciding
    whether to say GB or GiB."""
    body = (await client.get("/api/fs/space",
                             params={"path": str(tmp_path)})).json()
    assert isinstance(body["free_bytes"], int)
    assert isinstance(body["total_bytes"], int)


# --- the docs the gate names --------------------------------------------------

async def test_the_openapi_schema_is_served(client):
    r = await client.get("/api/openapi.json")
    assert r.status_code == 200
    assert "/api/projects" in r.json()["paths"]


async def test_the_docs_page_loads(client):
    r = await client.get("/api/docs")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
