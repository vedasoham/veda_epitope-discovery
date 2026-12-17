"""Step 13: finding, counting and collecting every tool's main result.

The eleven tools do not agree on where a result goes or what it is called,
so the fixtures here use each one's real layout -- including the Raghava
tools' doubled folder and Vaxign-ML's output named after its input. A test
that invented a tidy layout would pass against code that cannot read a real
project.
"""

import json
import zipfile

import pytest


async def make_project(client, directory, name="Collected"):
    r = await client.post("/api/projects",
                          json={"name": name, "directory": str(directory)})
    assert r.status_code == 201, r.text
    return r.json()


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def a_few_results(root):
    """Four tools' output, each where that tool really puts it."""
    write(root / "algpred/algpred/algpred_results.csv",
          "Subject,Prediction\np1,Non-Allergen\np2,Allergen\n")
    write(root / "toxinpred/toxinpred/toxinpred_results.csv",
          "ID,Sequence,Prediction\np1,ACDEF,Non-Toxin\n")
    write(root / "deeploc2/results.csv",
          "Protein_ID,Localizations\nprot1,Cytoplasm\n")
    (root / "netmhcpan").mkdir(parents=True, exist_ok=True)
    (root / "netmhcpan/netmhc_results.json").write_text(json.dumps([
        {"protein_id": "prot1", "peptide": "ACDEFGHIK",
         "allele": "HLA-A02:01", "affinity": 120.0, "rank": 0.2,
         "level": "SB"},
        {"protein_id": "prot1", "peptide": "CDEFGHIKL",
         "allele": "HLA-A02:01", "affinity": 900.0, "rank": 1.4,
         "level": "WB"},
    ]))
    # The stats file sits beside the results with a very similar name and is
    # not predictions. A glob that swept it up would make the row count a
    # lie, so it is here to be excluded.
    (root / "netmhcpan/netmhc_stats.json").write_text(
        json.dumps({"n_peptides": 2, "n_alleles": 1}))


# --- the summary --------------------------------------------------------------

async def test_every_tool_is_listed_whether_it_ran_or_not(client,
                                                          project_dir):
    """A table that omitted the absent ones could not tell you step 9 never
    happened."""
    created = await make_project(client, project_dir)
    a_few_results(project_dir)

    body = (await client.get(
        f"/api/projects/{created['id']}/results")).json()
    assert body["n_tools"] == 11
    assert body["n_found"] == 4
    assert [r["step"] for r in body["rows"]] == list(range(2, 13))

    found = {r["key"]: r for r in body["rows"]}
    assert found["algpred"]["found"] is True
    assert found["algpred"]["rows"] == 2
    assert found["algpred"]["source"] == "algpred/algpred/algpred_results.csv"
    assert found["il2pred"]["found"] is False
    assert found["il2pred"]["rows"] is None


async def test_the_stats_file_is_not_counted_as_predictions(client,
                                                            project_dir):
    created = await make_project(client, project_dir)
    a_few_results(project_dir)
    body = (await client.get(
        f"/api/projects/{created['id']}/results")).json()
    netmhc = next(r for r in body["rows"] if r["key"] == "netmhcpan")
    assert netmhc["rows"] == 2
    assert netmhc["source"] == "netmhcpan/netmhc_results.json"


async def test_the_three_kpi_numbers_add_up(client, project_dir):
    created = await make_project(client, project_dir)
    a_few_results(project_dir)
    body = (await client.get(
        f"/api/projects/{created['id']}/results")).json()
    assert body["total_rows"] == 2 + 1 + 1 + 2
    assert body["total_kb"] > 0
    assert body["on_disk"] is None       # nothing collected yet


async def test_an_empty_project_is_an_honest_zero(client, project_dir):
    created = await make_project(client, project_dir)
    body = (await client.get(
        f"/api/projects/{created['id']}/results")).json()
    assert (body["n_found"], body["total_rows"]) == (0, 0)
    assert all(r["rows"] is None for r in body["rows"])


async def test_a_result_that_cannot_be_parsed_reports_the_error(client,
                                                                project_dir):
    """One unreadable file must not take the other ten rows down with it."""
    created = await make_project(client, project_dir)
    a_few_results(project_dir)
    (project_dir / "deeptmhmm").mkdir(parents=True, exist_ok=True)
    (project_dir / "deeptmhmm/result.json").write_text("{ not json")

    body = (await client.get(
        f"/api/projects/{created['id']}/results")).json()
    row = next(r for r in body["rows"] if r["key"] == "deeptmhmm")
    assert row["found"] is True
    assert row["error"]
    assert body["n_found"] == 5


# --- collecting ---------------------------------------------------------------

async def test_collecting_writes_a_tidy_copy_and_leaves_the_originals(
        client, project_dir):
    created = await make_project(client, project_dir)
    a_few_results(project_dir)
    original = project_dir / "algpred/algpred/algpred_results.csv"
    before = original.read_bytes()

    r = await client.post(f"/api/projects/{created['id']}/results/collect")
    assert r.status_code == 200, r.text
    body = r.json()

    assert {f["name"] for f in body["files"]} == {
        "02_netmhcpan.csv", "05_deeploc.csv", "08_algpred.csv",
        "09_toxinpred.csv"}
    assert (project_dir / "results/08_algpred.csv").exists()
    assert original.read_bytes() == before, "this is a copy, not a move"


async def test_the_workbook_has_one_sheet_per_tool_in_pipeline_order(
        client, project_dir):
    created = await make_project(client, project_dir)
    a_few_results(project_dir)
    r = await client.post(f"/api/projects/{created['id']}/results/collect")
    body = r.json()
    assert [s["name"] for s in body["sheets"]] == [
        "02_netmhcpan", "05_deeploc", "08_algpred", "09_toxinpred"]
    assert all(s["truncated"] is False for s in body["sheets"])
    assert (project_dir / "results" / body["workbook"]).exists()


async def test_the_archive_holds_the_collected_csvs(client, project_dir):
    created = await make_project(client, project_dir)
    a_few_results(project_dir)
    body = (await client.post(
        f"/api/projects/{created['id']}/results/collect")).json()
    archive = project_dir / "results" / body["archive"]
    with zipfile.ZipFile(archive) as bundle:
        assert sorted(bundle.namelist()) == [
            "02_netmhcpan.csv", "05_deeploc.csv", "08_algpred.csv",
            "09_toxinpred.csv"]


async def test_collecting_an_empty_project_still_answers(client, project_dir):
    """openpyxl refuses a workbook with no sheets, so this is the case that
    used to be a 500."""
    created = await make_project(client, project_dir)
    r = await client.post(f"/api/projects/{created['id']}/results/collect")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["files"] == []
    assert body["archive"] is None
    assert (project_dir / "results" / body["workbook"]).exists()


# --- what is on disk, and getting it back -------------------------------------

async def test_the_collected_state_survives_a_fresh_look(client,
                                                         project_dir):
    """The Streamlit page kept this in session state, so a refresh lost the
    download buttons for files sitting right there in results/."""
    created = await make_project(client, project_dir)
    a_few_results(project_dir)
    await client.post(f"/api/projects/{created['id']}/results/collect")

    body = (await client.get(
        f"/api/projects/{created['id']}/results")).json()
    assert body["on_disk"]["n_files"] == 4
    assert body["on_disk"]["workbook"] == "veda_all_results.xlsx"
    assert body["on_disk"]["archive"] == "veda_results.zip"
    assert all(r["collected"] for r in body["rows"] if r["found"])


async def test_a_collected_file_downloads_with_a_usable_content_type(
        client, project_dir):
    created = await make_project(client, project_dir)
    a_few_results(project_dir)
    await client.post(f"/api/projects/{created['id']}/results/collect")

    r = await client.get(
        f"/api/projects/{created['id']}/results/files/08_algpred.csv")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert "Non-Allergen" in r.text

    r = await client.get(f"/api/projects/{created['id']}"
                         "/results/files/veda_all_results.xlsx")
    assert r.status_code == 200
    assert "spreadsheetml" in r.headers["content-type"]


async def test_asking_for_something_not_collected_says_to_collect(
        client, project_dir):
    created = await make_project(client, project_dir)
    a_few_results(project_dir)
    r = await client.get(
        f"/api/projects/{created['id']}/results/files/08_algpred.csv")
    assert r.status_code == 404
    assert "Collect" in r.json()["detail"]


@pytest.mark.parametrize("name", [
    "../project_data.json",
    "..%2F..%2Fetc%2Fpasswd",
    "%2Fetc%2Fpasswd",
    # A bare ".." is not in this list: an HTTP client resolves it against
    # the path before sending, so the request that leaves is for
    # /results and never reaches the handler at all. Encoded, it arrives.
    "%2E%2E",
    "%2E",
])
async def test_a_name_cannot_reach_outside_the_results_folder(
        client, project_dir, name):
    created = await make_project(client, project_dir)
    a_few_results(project_dir)
    await client.post(f"/api/projects/{created['id']}/results/collect")
    r = await client.get(
        f"/api/projects/{created['id']}/results/files/{name}")
    assert r.status_code == 404
    assert b"project_data" not in r.content
    assert b"root:" not in r.content


async def test_the_deeptmhmm_result_is_found_where_its_worker_writes_it(
        client, project_dir):
    """`<project>/deeptmhmm/deeptmhmm/result.json`, one level deeper.

    `pipeline.run_deeptmhmm` derives its own output directory inside the
    step folder, which the step page has always known -- its Result JSON
    row points at the right file. The collector's patterns were relative
    to the project and stopped one level short, so a DeepTMHMM run that
    took thirty-eight minutes and finished was reported as "not run" on
    the Results page and left out of the workbook and the zip.
    """
    created = await make_project(client, project_dir)
    out = project_dir / "deeptmhmm" / "deeptmhmm"
    out.mkdir(parents=True)
    (out / "result.json").write_text(json.dumps({
        "summary": {"protein_types": {"TM": 1, "GLOB": 1}},
        "proteins": [
            {"class": "SYN0001", "sequence": "MKA", "topology": "III"},
            {"class": "SYN0002", "sequence": "MKB", "topology": "OOO"},
        ],
    }))

    body = (await client.get(f"/api/projects/{created['id']}/results")).json()
    row = next(r for r in body["rows"] if r["tool"] == "DeepTMHMM")
    assert row["rows"] == 2
    assert row["source"].endswith("deeptmhmm/deeptmhmm/result.json")


async def test_the_deeptmhmm_table_opens_with_the_protein_s_name(
        client, project_dir):
    """Not with a 350-character topology string in column two.

    The columns came out in whatever order the worker's dict was built in:
    class, topology, id, length, num_tmrs. Opening the CSV showed a wall
    of I's before it showed which protein they belonged to.
    """
    created = await make_project(client, project_dir)
    out = project_dir / "deeptmhmm" / "deeptmhmm"
    out.mkdir(parents=True)
    (out / "result.json").write_text(json.dumps({"proteins": [
        {"class": "GLOB", "sequence": "MKA", "topology": "III",
         "id": "sp|SYN0001|OMPA_SYNTH", "length": 3, "num_tmrs": 0},
    ]}))

    r = await client.post(f"/api/projects/{created['id']}/results/collect",
                          json={})
    assert r.status_code == 200, r.text
    text = (project_dir / "results" / "06_deeptmhmm.csv").read_text()
    header = text.splitlines()[0]
    assert header == "id,class,length,num_tmrs,topology"
    # And the sequence is still left out: it makes the table unreadable
    # and predicted_topologies.3line has it.
    assert "sequence" not in header


# --- an archive that matches what is in it ------------------------------------
# Collecting always built the zip, even with nothing to put in it. The
# collect response knew better and returned `archive: None`, but the file
# was on disk by then, so the results page -- which reads the folder, not
# the response -- offered a "Zip of CSVs" download of a 22-byte archive
# holding nothing. The two endpoints contradicted each other about the
# same project.

async def test_an_empty_collect_leaves_no_archive_to_offer(client,
                                                           project_dir):
    created = await make_project(client, project_dir)
    r = await client.post(f"/api/projects/{created['id']}/results/collect")
    assert r.json()["archive"] is None
    assert not (project_dir / "results" / "veda_results.zip").exists()

    body = (await client.get(
        f"/api/projects/{created['id']}/results")).json()
    assert body["on_disk"] is None or body["on_disk"]["archive"] is None


async def test_a_stale_archive_does_not_outlive_the_results_it_held(
        client, project_dir):
    """Collect, delete the tools' output, collect again.

    The second collect finds nothing, so the first collect's zip no longer
    describes this project. Left behind it is a download of results that
    are not there any more.
    """
    import shutil
    created = await make_project(client, project_dir)
    a_few_results(project_dir)
    await client.post(f"/api/projects/{created['id']}/results/collect")
    archive = project_dir / "results" / "veda_results.zip"
    assert archive.exists()

    for sub in ("algpred", "toxinpred", "deeploc2", "netmhcpan"):
        shutil.rmtree(project_dir / sub, ignore_errors=True)
    r = await client.post(f"/api/projects/{created['id']}/results/collect")
    assert r.json()["files"] == []
    assert not archive.exists()


async def test_an_archive_that_is_offered_is_never_empty(client, project_dir):
    """The property, stated directly against the file."""
    created = await make_project(client, project_dir)
    a_few_results(project_dir)
    await client.post(f"/api/projects/{created['id']}/results/collect")
    body = (await client.get(
        f"/api/projects/{created['id']}/results")).json()
    name = body["on_disk"]["archive"]
    assert name is not None
    with zipfile.ZipFile(project_dir / "results" / name) as bundle:
        assert bundle.namelist()
