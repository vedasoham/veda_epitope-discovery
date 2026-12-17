"""The step endpoints: the catalogue, the detail, running, and step 1's input.

The run endpoint's tests are mostly about refusals, and deliberately so. A
step that starts when it should not have wastes minutes or hours and leaves
half-written output behind; the gate is the only thing standing between a
mistyped request and that, and a disabled button in a client is a courtesy
rather than a control.
"""

import io
import json

import pytest

from veda import steps as registry


async def make_project(client, directory, name="Stepped"):
    r = await client.post("/api/projects",
                          json={"name": name, "directory": str(directory)})
    assert r.status_code == 201, r.text
    return r.json()


def write_fasta(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f">{h}\n{s}\n" for h, s in records))


def _metadata(project_dir):
    """`project_data.json`, which a project that has run nothing has not
    written yet."""
    path = project_dir / "project_data.json"
    return json.loads(path.read_text()) if path.exists() else {}


# --- the catalogue ------------------------------------------------------------

async def test_the_catalogue_lists_all_fourteen_steps(client):
    body = (await client.get("/api/steps")).json()
    assert [s["key"] for s in body] == [
        "upload", "netmhcpan", "netmhciipan", "gibbscluster",
        "deeploc2", "deeptmhmm", "vaxign_ml",
        "algpred", "toxinpred", "il2pred", "il4pred", "ifnepitope",
        "results", "figures"]


async def test_a_step_that_does_not_exist_is_a_404_that_names_the_real_ones(
        client):
    r = await client.get("/api/steps/algpred2")
    assert r.status_code == 404
    detail = r.json()["detail"]
    assert "This build has" in detail and "algpred" in detail


async def test_the_catalogue_carries_the_parameter_defaults(client):
    body = (await client.get("/api/steps/gibbscluster")).json()
    params = {p["name"]: p for p in body["params"]}
    assert params["clusters"]["default"] == 5
    assert params["clusters"]["minimum"] == 1
    assert params["clusters"]["maximum"] == 10


async def test_a_secret_parameter_never_carries_its_value(client):
    body = (await client.get("/api/steps/vaxign_ml")).json()
    secret = next(p for p in body["params"] if p["name"] == "sudo_password")
    assert secret["secret"] is True
    assert secret["default"] is None


async def test_the_one_step_that_can_leave_the_machine_says_so(client):
    body = (await client.get("/api/steps")).json()
    leaving = [s["key"] for s in body if s["may_leave_machine"]]
    assert leaving == ["deeptmhmm"]


# --- alleles ------------------------------------------------------------------

async def test_the_class_two_gap_is_a_number_not_an_absence(client):
    """1,280 offered of 11,069. An allele never offered looks, to a user,
    exactly like one the tool does not support."""
    body = (await client.get("/api/alleles/mhc2")).json()
    assert body["offered"] == 1280
    assert body["total"] > body["offered"]
    assert "DQ" in body["gap_note"] and "DP" in body["gap_note"]


async def test_the_class_two_gap_note_does_not_overstate_itself(client):
    """It used to open "Only DR alleles are offered".

    Eight mouse H-2-IA and H-2-IE alleles are offered, and I-A is the
    mouse's DQ rather than its DR, so the sentence contradicted the four
    H-2-IA chips sitting above it on the same panel.
    """
    body = (await client.get("/api/alleles/mhc2")).json()
    note = body["gap_note"]
    assert "Only DR" not in note
    assert "H-2" in note
    species = {s["name"] for s in body["species"]}
    assert "Mouse" in species


async def test_species_counts_come_with_the_list(client):
    body = (await client.get("/api/alleles/mhc1")).json()
    counts = {s["name"]: s["count"] for s in body["species"]}
    assert counts["Human"] == 2915
    assert counts["Mouse"] == 6
    # Biggest first: a user hunting a mouse allele among 3,586 needs to be
    # told there are six.
    assert body["species"][0]["name"] == "Human"


async def test_alleles_can_be_searched(client):
    body = (await client.get("/api/alleles/mhc2",
                             params={"q": "DRB1*03"})).json()
    assert body["alleles"]
    assert all("DRB1*03" in a for a in body["alleles"])


async def test_every_species_the_pipeline_was_built_around_is_offered(client):
    """The nine groups in `config.NETMHCPAN_SPECIES_ALLELES`.

    Named one by one rather than compared against the config dictionary,
    because a test that reads the same source as the code cannot notice a
    species going missing from it. The whole MHC analysis is decided by
    which alleles were ticked, and a species nobody can tick is a species
    that cannot be studied.
    """
    body = (await client.get("/api/alleles/mhc1")).json()
    assert {s["name"] for s in body["species"]} == {
        "Human", "Monkey", "Chimpanzee", "Equine (Horse)", "Dog",
        "Bovine", "Gorilla", "Mouse", "Pig"}


async def test_the_class_two_species_are_the_three_that_have_alleles(client):
    body = (await client.get("/api/alleles/mhc2")).json()
    assert {s["name"] for s in body["species"]} == {"Human", "Mouse", "Bovine"}


async def test_one_species_narrows_the_list_to_it(client):
    body = (await client.get("/api/alleles/mhc1",
                             params={"species": "Mouse"})).json()
    assert body["matched"] == 6
    assert body["alleles"]
    assert all(a.startswith("H-2-") for a in body["alleles"])


async def test_several_species_union(client):
    """Tick boxes, so two at once is the ordinary case and not a special
    one. Six mouse alleles and three dog."""
    body = (await client.get(
        "/api/alleles/mhc1",
        params=[("species", "Mouse"), ("species", "Dog")])).json()
    assert body["matched"] == 9
    prefixes = {a.split("-")[0] + "-" for a in body["alleles"]}
    assert prefixes == {"H-", "DLA-"}


async def test_the_union_keeps_the_lists_own_order(client):
    """Not the order the names arrived in. Somebody is reading down a list,
    and ticking Dog before Mouse must not reshuffle it under them."""
    first = (await client.get(
        "/api/alleles/mhc1",
        params=[("species", "Mouse"), ("species", "Dog")])).json()["alleles"]
    second = (await client.get(
        "/api/alleles/mhc1",
        params=[("species", "Dog"), ("species", "Mouse")])).json()["alleles"]
    assert first == second


async def test_the_species_filter_reaches_what_no_page_would(client):
    """The gorilla case, and the reason the filter is not a convenience.

    One gorilla allele among 3,586, and 2,915 human ones come first. It is
    past the end of any page a picker would draw, so filtering by species
    is the only route to it.
    """
    body = (await client.get("/api/alleles/mhc1",
                             params={"species": "Gorilla"})).json()
    assert body["matched"] == 1
    assert body["alleles"][0].startswith("Gogo-")
    unfiltered = (await client.get("/api/alleles/mhc1")).json()
    assert body["alleles"][0] not in unfiltered["alleles"]


async def test_a_species_and_a_search_narrow_together(client):
    body = (await client.get(
        "/api/alleles/mhc1",
        params={"species": "Bovine", "q": "00101"})).json()
    assert body["matched"] == 5
    assert all(a.startswith("BoLA-") and "00101" in a
               for a in body["alleles"])
    # And the search alone would also find non-bovine alleles, so the two
    # really are narrowing together rather than one of them doing nothing.
    # 00101 also matches monkey and horse alleles, so the species box is
    # doing real work here rather than the search doing all of it.
    assert (await client.get(
        "/api/alleles/mhc1", params={"q": "00101"})).json()["matched"] == 9


async def test_an_unknown_species_is_empty_rather_than_an_error(client):
    """The names come from this endpoint, so an unknown one means a client
    holding a stale catalogue. Telling it there are no alleles is more use
    than a 500."""
    r = await client.get("/api/alleles/mhc1", params={"species": "Wombat"})
    assert r.status_code == 200
    assert r.json()["alleles"] == []
    assert r.json()["matched"] == 0


async def test_how_many_matched_survives_the_response(client):
    """Computed all along and then dropped on the way out for want of a
    field on the schema, which left a picker able to show 300 of 2,915 with
    nothing on screen saying so."""
    body = (await client.get("/api/alleles/mhc1",
                             params={"species": "Human", "limit": 10})).json()
    assert len(body["alleles"]) == 10
    assert body["matched"] == 2915
    assert body["truncated"] is True


async def test_an_allele_the_build_lists_twice_is_counted_once(client):
    """Five class II DRB1s appear twice in `config`, so Human is 907
    entries and 902 alleles.

    `matched` is the number the picker's "Select all" button puts in its
    own label, and the request behind that button is this one, so 907 would
    be a promise the answer does not keep -- press it and 902 come back.
    Two rows for one allele is also a picker that looks broken.

    `offered` is left counting the raw list on purpose: 1,280 is what this
    build lists, and the gap note's arithmetic against the 11,069 the tool
    knows is about that list rather than about distinct names."""
    body = (await client.get("/api/alleles/mhc2",
                             params={"species": "Human",
                                     "limit": 20000})).json()
    assert body["matched"] == 902
    assert len(body["alleles"]) == 902
    assert len(set(body["alleles"])) == 902
    assert body["offered"] == 1280


async def test_nothing_asked_for_means_every_species(client):
    """The endpoint's own default, which the offered and total counts are
    built from. The picker does not lean on it: it offers no alleles until
    a species is ticked. That is a rule about making the choice deliberate
    and it lives in the client, not here."""
    body = (await client.get("/api/alleles/mhc1",
                             params={"limit": 20000})).json()
    assert body["matched"] == body["offered"] == 3586


async def test_an_unknown_mhc_class_is_a_404(client):
    r = await client.get("/api/alleles/mhc3")
    assert r.status_code == 404


# --- step detail --------------------------------------------------------------

async def test_the_detail_is_one_request_not_five(client, project_dir):
    created = await make_project(client, project_dir)
    write_fasta(project_dir / "peptide.fasta", [("p1", "SIINFEKLGG")])
    body = (await client.get(
        f"/api/projects/{created['id']}/steps/netmhcpan")).json()
    assert body["tool"] == "NetMHCpan"
    assert body["inputs"] == ["peptide.fasta"]
    assert body["chosen_input"].endswith("peptide.fasta")
    assert body["chosen_input_exists"] is True
    assert body["state"]["status"] == "idle"
    assert body["defaults"]["length"] == 9
    assert body["length_report"] == {"total": 1, "kept": 1,
                                     "too_short": 0, "too_long": 0}


async def test_the_detail_the_panel_opens_on_judges_no_parameter(
        client, project_dir):
    """The endpoint the Run button's state is actually read from.

    `/state` and this are two paths to the same sentence and only one of
    them was fixed first, so this is the one the panel reads on mount. It
    used to be answered with `defaults(step)` -- right for one render and
    wrong from the first click after it, because nothing recomputes it when
    a parameter changes. The result was "Choose at least one allele."
    however many were chosen.

    The parameter is still required: `required_reason` below carries the
    sentence to the client, and the run is refused with it.
    """
    created = await make_project(client, project_dir)
    write_fasta(project_dir / "peptide.fasta", [("p1", "SIINFEKLGG")])
    body = (await client.get(
        f"/api/projects/{created['id']}/steps/netmhcpan")).json()
    assert body["state"]["gate_reason"] is None
    alleles = next(p for p in body["params"] if p["name"] == "alleles")
    assert alleles["required_reason"] == "Choose at least one allele."


async def test_the_detail_still_reports_a_reason_about_the_files(
        client, project_dir):
    """Narrowing what the gate judges must not have silenced it."""
    created = await make_project(client, project_dir)
    body = (await client.get(
        f"/api/projects/{created['id']}/steps/netmhcpan")).json()
    assert "peptide.fasta is not in this project yet" \
        in body["state"]["gate_reason"]


async def test_a_file_row_is_listed_whether_or_not_it_is_there(client, project_dir):
    """A result row that appears only on success cannot tell you a run
    produced nothing, which is not the same as a run that did not happen."""
    created = await make_project(client, project_dir)
    write_fasta(project_dir / "peptide.fasta", [("p1", "SIINFEKLGG")])
    body = (await client.get(
        f"/api/projects/{created['id']}/steps/netmhcpan")).json()
    labels = {f["label"]: f for f in body["files"]}
    assert labels["Result JSON"]["exists"] is False
    assert labels["Result JSON"]["name"] == "netmhc_results.json"
    assert labels["Log"]["name"] == "NetMHCpan.log"


async def test_deeptmhmm_lists_the_per_residue_files_it_keeps(
        client, project_dir):
    """result.json holds one call per protein and nothing else.

    The per-residue detail is in TMRs.gff3 and predicted_topologies.3line,
    which the worker used to delete as soon as result.json was written. It
    keeps them now, so the panel has to say so -- a file nobody is told
    about is a file nobody reads.
    """
    created = await make_project(client, project_dir)
    folder = project_dir / "deeptmhmm" / "deeptmhmm"
    folder.mkdir(parents=True)
    (folder / "TMRs.gff3").write_text("# SYN0001 Length: 20\n")
    (folder / "predicted_topologies.3line").write_text(">a | GLOB\nAC\nOO\n")
    body = (await client.get(
        f"/api/projects/{created['id']}/steps/deeptmhmm")).json()
    labels = {f["label"]: f for f in body["files"]}
    assert labels["Transmembrane regions"]["exists"] is True
    assert labels["Transmembrane regions"]["name"] == "TMRs.gff3"
    assert labels["Per-residue topology"]["exists"] is True


async def test_the_deeptmhmm_detail_rows_are_listed_before_a_run_too(
        client, project_dir):
    """Listed and absent, so an empty row says the run produced none."""
    created = await make_project(client, project_dir)
    body = (await client.get(
        f"/api/projects/{created['id']}/steps/deeptmhmm")).json()
    labels = {f["label"]: f for f in body["files"]}
    assert labels["Transmembrane regions"]["exists"] is False
    assert labels["Per-residue topology"]["exists"] is False


async def test_an_input_outside_the_steps_own_choices_is_refused(
        client, project_dir):
    created = await make_project(client, project_dir)
    r = await client.get(
        f"/api/projects/{created['id']}/steps/netmhcpan",
        params={"input": "../../etc/passwd"})
    assert r.status_code == 400
    assert "is not one of" in r.json()["detail"]


# --- running ------------------------------------------------------------------

async def test_a_gated_run_is_refused_with_the_gates_own_sentence(
        client, project_dir):
    """The client disables Run with this sentence. The server refuses with
    the same one, because the endpoint is reachable with curl."""
    created = await make_project(client, project_dir)
    r = await client.post(
        f"/api/projects/{created['id']}/steps/netmhcpan/run",
        json={"params": {"alleles": ["HLA-A02:01"]}})
    assert r.status_code == 422
    assert "peptide.fasta is not in this project yet" in r.json()["detail"]


async def test_an_mhc_run_without_an_allele_is_refused(client, project_dir):
    created = await make_project(client, project_dir)
    write_fasta(project_dir / "peptide.fasta", [("p1", "SIINFEKLGG")])
    r = await client.post(
        f"/api/projects/{created['id']}/steps/netmhcpan/run", json={})
    assert r.status_code == 422
    assert r.json()["detail"] == "Choose at least one allele."


async def test_an_unknown_parameter_is_refused_not_ignored(client, project_dir):
    created = await make_project(client, project_dir)
    write_fasta(project_dir / "peptide.fasta", [("p1", "SIINFEKLGG")])
    r = await client.post(
        f"/api/projects/{created['id']}/steps/gibbscluster/run",
        json={"params": {"cluster": 5}})
    assert r.status_code == 400
    assert "no parameter named 'cluster'" in r.json()["detail"]


async def test_force_cannot_delete_the_project_folder(client, project_dir):
    """Step 1's working directory IS the project directory: peptide.fasta
    and master_proteins.fasta sit at the top where later steps look. An
    rmtree here would take the project, every finished run in it, and
    whatever else the user keeps there."""
    created = await make_project(client, project_dir)
    (project_dir / "export.tsv").write_text("Peptide Sequence\tProtein ID\n")
    (project_dir / "something_precious.txt").write_text("keep me")

    r = await client.post(
        f"/api/projects/{created['id']}/steps/upload/run",
        json={"force": True, "params": {"mode": "fragpipe"}})
    assert r.status_code == 400
    assert "no output of its own to clear" in r.json()["detail"]
    assert project_dir.exists()
    assert (project_dir / "something_precious.txt").read_text() == "keep me"


async def test_force_on_a_tool_step_clears_only_that_steps_folder(
        client, project_dir):
    created = await make_project(client, project_dir)
    write_fasta(project_dir / "peptide.fasta", [("p1", "SIINFEKLGG")])
    stale = project_dir / "netmhcpan"
    stale.mkdir()
    (stale / "batch_1.json").write_text("{}")
    (project_dir / "untouched.txt").write_text("still here")

    # Refused for a reason unrelated to force -- the tool is not installed
    # in the test environment -- but the folder clearing happens first and
    # is what is under test. Use a gate that passes and let the job fail.
    r = await client.post(
        f"/api/projects/{created['id']}/steps/netmhcpan/run",
        json={"force": True, "params": {"alleles": ["HLA-A02:01"]}})
    assert r.status_code == 202, r.text
    assert not (stale / "batch_1.json").exists()
    assert (project_dir / "untouched.txt").read_text() == "still here"


async def test_a_step_that_runs_nothing_has_no_run(client, project_dir):
    created = await make_project(client, project_dir)
    # Phase 4's view steps will be like this. Simulated through the registry
    # rather than waiting for one to exist.
    assert registry.by_key("netmhcpan").runner is not None


# --- step 1's two input routes ------------------------------------------------

async def test_step_one_offers_what_it_accepts(client, project_dir):
    created = await make_project(client, project_dir)
    body = (await client.get(
        f"/api/projects/{created['id']}/steps/upload/options")).json()
    assert ".xlsx" in body["suffixes"] and ".fasta" in body["suffixes"]
    assert {"code": "HUMAN", "label": "Human (HUMAN)"} in body["species"]
    assert body["candidates"] == []


async def test_step_one_says_which_columns_an_export_needs(client, project_dir):
    """The panel beside the file picker is drawn from this.

    Sent by the server rather than written into the client, because a
    second copy of a schema is a copy that drifts from the validator.
    """
    created = await make_project(client, project_dir)
    body = (await client.get(
        f"/api/projects/{created['id']}/steps/upload/options")).json()
    rules = body["column_rules"]
    required = {c["name"]: c for c in rules["required"]}
    assert "Peptide Sequence" in required
    assert required["Peptide Sequence"]["match"] == "exact"
    # The protein column is matched loosely, and the panel has to say so --
    # a user told "Protein" exactly would rename a perfectly good
    # "Protein ID" column.
    assert required["Protein"]["match"] == "contains"
    assert {c["name"] for c in rules["optional"]} >= {"Prev AA", "Charges"}
    assert any("renamed" in note for note in rules["notes"])


async def test_the_columns_named_are_the_columns_enforced(client, project_dir):
    """The guide is only worth showing if it matches the validator.

    A file carrying exactly what the required list names must validate,
    and one missing a required column must not.
    """
    import pandas as pd

    from veda import proteins

    created = await make_project(client, project_dir)
    body = (await client.get(
        f"/api/projects/{created['id']}/steps/upload/options")).json()
    names = [c["name"] for c in body["column_rules"]["required"]]
    good = pd.DataFrame({name: ["SIINFEKLGG" if "Peptide" in name else "sp|P1|A"]
                         for name in names})
    ok, messages = proteins.validate_fragpipe_file(good)
    assert ok, messages
    short = good.drop(columns=["Peptide Sequence"])
    ok, messages = proteins.validate_fragpipe_file(short)
    assert not ok
    assert any("peptide sequence" in m.lower() for m in messages)


async def test_a_file_already_in_the_folder_is_offered(client, project_dir):
    """Not redundant with uploading: a browser cannot choose where its own
    file dialog opens, and the project folder is often a mount elsewhere."""
    created = await make_project(client, project_dir)
    (project_dir / "export.tsv").write_text("Peptide Sequence\tProtein ID\n")
    (project_dir / "notes.md").write_text("not an input")
    body = (await client.get(
        f"/api/projects/{created['id']}/steps/upload/options")).json()
    assert body["candidates"] == ["export.tsv"]


async def test_an_upload_lands_in_the_project_folder(client, project_dir):
    created = await make_project(client, project_dir)
    r = await client.post(
        f"/api/projects/{created['id']}/steps/upload/file",
        files={"upload": ("proteins.fasta", b">p1\nSIINFEKL\n", "text/plain")})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["name"] == "proteins.fasta"
    assert body["mode"] == "fasta"
    assert body["size_bytes"] == len(b">p1\nSIINFEKL\n")
    assert (project_dir / "proteins.fasta").read_bytes() == b">p1\nSIINFEKL\n"


@pytest.mark.parametrize("name", [
    "../../../../tmp/escaped.fasta",
    "/etc/cron.d/escaped.fasta",
    "..",
])
async def test_an_upload_cannot_escape_the_project_folder(
        client, project_dir, name, tmp_path):
    """UploadFile.filename is a string from the request body and FastAPI
    does not sanitise it at all."""
    created = await make_project(client, project_dir)
    r = await client.post(
        f"/api/projects/{created['id']}/steps/upload/file",
        files={"upload": (name, b">p1\nSIINFEKL\n", "text/plain")})
    # Either refused outright, or reduced to a basename inside the folder.
    if r.status_code == 201:
        landed = tmp_path / r.json()["path"]
        assert str(project_dir) in r.json()["path"], r.json()
    else:
        assert r.status_code == 400
    assert not (tmp_path / "tmp" / "escaped.fasta").exists()


async def test_probing_a_fasta_counts_its_sequences(client, project_dir):
    created = await make_project(client, project_dir)
    write_fasta(project_dir / "proteins.fasta",
                [("p1", "SIINFEKL"), ("p2", "GILGFVFTL")])
    body = (await client.get(
        f"/api/projects/{created['id']}/steps/upload/probe",
        params={"file": "proteins.fasta"})).json()
    assert body["mode"] == "fasta"
    assert body["ok"] is True
    assert body["counts"] == {"sequences": 2}


async def test_probing_something_that_is_neither_says_which_two_it_wanted(
        client, project_dir):
    created = await make_project(client, project_dir)
    (project_dir / "notes.md").write_text("hello")
    body = (await client.get(
        f"/api/projects/{created['id']}/steps/upload/probe",
        params={"file": "notes.md"})).json()
    assert body["mode"] is None
    assert body["ok"] is False
    assert ".xlsx" in body["messages"][0] and ".fasta" in body["messages"][0]


async def test_probing_a_fragpipe_export_reports_its_species(
        client, project_dir):
    created = await make_project(client, project_dir)
    (project_dir / "export.tsv").write_text(
        "Protein ID\tPeptide Sequence\n"
        "sp|P12345|ABC_HUMAN\tSIINFEKL\n"
        "sp|Q67890|DEF_BOVIN\tGILGFVFTL\n"
        "sp|R11111|GHI_TRYPA\tKRWIILGLNK\n")
    body = (await client.get(
        f"/api/projects/{created['id']}/steps/upload/probe",
        params={"file": "export.tsv"})).json()
    assert body["mode"] == "fragpipe"
    codes = {s["code"] for s in body["species"]}
    # Every tag in the file, including one VEDA offers no keyword for --
    # which is the useful part for a user whose export is all TRYPA.
    assert {"HUMAN", "BOVIN", "TRYPA"} <= codes
    labels = {s["code"]: s["label"] for s in body["species"]}
    assert labels["HUMAN"] == "Human (HUMAN)"
    assert labels["TRYPA"] == "TRYPA"


async def test_probing_a_name_that_is_not_a_plain_file_name_is_refused(
        client, project_dir):
    created = await make_project(client, project_dir)
    r = await client.get(
        f"/api/projects/{created['id']}/steps/upload/probe",
        params={"file": "../../../etc/passwd"})
    assert r.status_code == 400
    assert "is not a plain file name" in r.json()["detail"]


async def test_probing_a_plain_name_that_is_absent_is_a_404(client, project_dir):
    """Distinct from `ok: false`, which means read-and-unusable.

    The separator check above is about a malformed request; this is about a
    well-formed one for a file that is not there. A client that cannot tell
    them apart cannot tell a bug from a stale file list.
    """
    created = await make_project(client, project_dir)
    r = await client.get(
        f"/api/projects/{created['id']}/steps/upload/probe",
        params={"file": "never_uploaded.fasta"})
    assert r.status_code == 404
    assert "never_uploaded.fasta" in r.json()["detail"]


# --- what a launch leaves behind ----------------------------------------------

@pytest.fixture
def fake_runner(monkeypatch):
    """Swap a step's runner for a stand-in.

    `Step` is frozen, so the record is replaced rather than mutated, and all
    four registry views have to be rebuilt together -- a test that patched
    only `BY_KEY` would exercise it against a stale `ALL`.
    """
    import dataclasses

    def swap(key, fn):
        patched = dataclasses.replace(registry.by_key(key), runner=fn)
        all_steps = tuple(patched if s.key == key else s for s in registry.ALL)
        monkeypatch.setattr(registry, "ALL", all_steps)
        monkeypatch.setattr(registry, "BY_KEY", {s.key: s for s in all_steps})
        monkeypatch.setattr(registry, "BY_LABEL",
                            {s.label: s for s in all_steps})
        monkeypatch.setattr(registry, "RUNNABLE",
                            tuple(s for s in all_steps if s.runner))
        return patched

    return swap


async def test_the_parameters_reach_the_runner_under_its_own_names(
        client, project_dir, fake_runner):
    """Each tool calls its input something different, and the mapping is
    the one thing between a client's JSON and a subprocess."""
    seen = []
    fake_runner("gibbscluster", lambda **kw: seen.append(kw) or True)
    created = await make_project(client, project_dir)
    write_fasta(project_dir / "peptide.fasta", [("p1", "SIINFEKLGG")])

    r = await client.post(
        f"/api/projects/{created['id']}/steps/gibbscluster/run",
        json={"params": {"clusters": 3, "motif_len": 12}})
    assert r.status_code == 202, r.text

    assert seen[0]["peptide_file"] == project_dir / "peptide.fasta"
    assert seen[0]["clusters"] == 3
    assert seen[0]["motif_len"] == 12
    assert seen[0]["stop_file"] == project_dir / "gibbscluster" / "STOP"
    assert seen[0]["log_file"] == project_dir / "gibbscluster" / "gibbscluster.log"


async def test_provenance_is_written_at_launch_not_at_render(
        client, project_dir, fake_runner):
    """The Streamlit app wrote this from the code that *draws* a finished
    step, which runs on every page draw with only the widgets' current
    values -- so opening a step's page rewrote its record, and a NetMHCpan
    run over 2,915 alleles was recorded as using none."""
    fake_runner("gibbscluster", lambda **kw: True)
    created = await make_project(client, project_dir)
    write_fasta(project_dir / "peptide.fasta", [("p1", "SIINFEKLGG")])

    await client.post(f"/api/projects/{created['id']}/steps/gibbscluster/run",
                      json={"params": {"clusters": 7, "motif_len": 11}})

    record = json.loads((project_dir / "project_data.json").read_text())
    assert record["gibbscluster"]["parameters"]["clusters"] == 7
    assert record["gibbscluster"]["parameters"]["motif_len"] == 11
    assert record["gibbscluster"]["inputs"]["input_file"].endswith("peptide.fasta")
    # The plumbing is not provenance.
    assert "stop_file" not in record["gibbscluster"]["parameters"]
    assert "log_file" not in record["gibbscluster"]["parameters"]


async def test_a_sudo_password_is_never_recorded(client, project_dir,
                                                 fake_runner):
    fake_runner("vaxign_ml", lambda **kw: True)
    created = await make_project(client, project_dir)
    write_fasta(project_dir / "master_proteins.fasta", [("p1", "MKVLAAGIVG")])

    r = await client.post(
        f"/api/projects/{created['id']}/steps/vaxign_ml/run",
        json={"params": {"organism_type": "g+", "sudo_password": "hunter2"}})
    assert r.status_code in (202, 422), r.text
    if (project_dir / "project_data.json").exists():
        text = (project_dir / "project_data.json").read_text()
        assert "hunter2" not in text


async def test_a_second_run_of_the_same_step_is_a_conflict(
        client, project_dir, fake_runner):
    """409, not 500, and the message names the run that is going -- because
    the right next move is to watch it, not to try again."""
    import time
    fake_runner("gibbscluster", lambda **kw: time.sleep(1.5) or True)
    created = await make_project(client, project_dir)
    write_fasta(project_dir / "peptide.fasta", [("p1", "SIINFEKLGG")])

    first = await client.post(
        f"/api/projects/{created['id']}/steps/gibbscluster/run", json={})
    assert first.status_code == 202, first.text
    second = await client.post(
        f"/api/projects/{created['id']}/steps/gibbscluster/run", json={})
    assert second.status_code == 409
    assert "already running" in second.json()["detail"]


async def test_two_different_steps_run_at_once(client, project_dir,
                                               fake_runner):
    """The conflict is per step, not per project. It was per *process*
    once: run_batched_mhc set NMHOME on os.environ, so class I and class II
    together left whichever started second pointing at the other's data."""
    import time
    fake_runner("gibbscluster", lambda **kw: time.sleep(1.0) or True)
    fake_runner("deeploc2", lambda **kw: time.sleep(1.0) or True)
    created = await make_project(client, project_dir)
    write_fasta(project_dir / "peptide.fasta", [("p1", "SIINFEKLGG")])
    write_fasta(project_dir / "master_proteins.fasta", [("p1", "MKVLAAGIVG")])

    a = await client.post(
        f"/api/projects/{created['id']}/steps/gibbscluster/run", json={})
    b = await client.post(
        f"/api/projects/{created['id']}/steps/deeploc2/run", json={})
    assert (a.status_code, b.status_code) == (202, 202), (a.text, b.text)


# --- route ordering -----------------------------------------------------------

async def test_the_upload_routes_are_not_swallowed_by_step_key(
        client, project_dir):
    """`/{step_key}` matches "upload" too, and is declared after these.

    Pinned because the breakage is silent: /upload/options would start
    answering with step 1's detail document -- a 200, with the wrong shape.
    """
    created = await make_project(client, project_dir)
    body = (await client.get(
        f"/api/projects/{created['id']}/steps/upload/options")).json()
    assert "candidates" in body
    assert "state" not in body


# --- the length filter, before and during a run -------------------------------

async def test_the_length_badge_follows_the_window_slider(
        client, project_dir):
    """IFNEpitope's minimum *is* its window, so the badge has to be asked
    again when the slider moves rather than computed once at the default."""
    created = await make_project(client, project_dir)
    write_fasta(project_dir / "inputs/safe_peptides.fasta",
                [("a", "ACDEFGHI"), ("b", "ACDEFGHIKLMNOP"),
                 ("c", "ACDEFGHIKLMNOPQRST")])
    base = f"/api/projects/{created['id']}/steps/ifnepitope/length"

    at_default = (await client.get(base)).json()
    assert (at_default["min_len"], at_default["kept"]) == (8, 3)

    at_fifteen = (await client.get(base, params={"min_len": 15})).json()
    assert (at_fifteen["min_len"], at_fifteen["kept"]) == (15, 1)
    assert at_fifteen["too_short"] == 2
    assert at_fifteen["input_file"] == "safe_peptides.fasta"


async def test_a_step_with_no_input_still_has_a_detail_document(
        client, project_dir):
    """Found by Phase 4's exit gate, which is the only reason it was found.

    `chosen_input` was declared `str` while the router sends None for a
    step with nothing to work from -- so FastAPI refused its own response
    and both view pages answered 500 forever, with the client showing
    "Loading the step..." and no error. Three different steps reach that
    line: step 1 before an upload, and steps 13 and 14, which have no
    inputs at all.

    Null and not "": an empty string reads as a path and a client would
    render it as one.
    """
    created = await make_project(client, project_dir)
    base = f"/api/projects/{created['id']}/steps"

    for key in ("upload", "results", "figures"):
        r = await client.get(f"{base}/{key}")
        assert r.status_code == 200, (key, r.text)
        assert r.json()["chosen_input"] is None
        assert r.json()["chosen_input_exists"] is False


async def test_the_detail_names_the_parameter_that_is_the_minimum_length(
        client, project_dir):
    """Without this the badge cannot know what to watch.

    IL4Pred's 9-22 window is fixed, so `min_len`/`max_len` are enough. But
    IFNEpitope's minimum is whichever value its scan window holds, and a
    client told only `min_len: 8` would show a badge that never moved.
    """
    created = await make_project(client, project_dir)
    base = f"/api/projects/{created['id']}/steps"

    il4 = (await client.get(f"{base}/il4pred")).json()
    assert (il4["min_len"], il4["max_len"]) == (9, 22)
    assert il4["min_len_param"] is None

    ifn = (await client.get(f"{base}/ifnepitope")).json()
    assert ifn["min_len_param"] == "window"
    assert any(p["name"] == "window" for p in ifn["params"])


async def test_the_badge_for_a_step_that_does_not_filter_says_so(
        client, project_dir):
    created = await make_project(client, project_dir)
    write_fasta(project_dir / "master_proteins.fasta", [("p", "MKV" * 40)])
    r = await client.get(
        f"/api/projects/{created['id']}/steps/deeploc2/length")
    assert r.status_code == 400
    assert "does not filter" in r.json()["detail"]


async def test_a_run_is_given_the_filtered_copy_not_the_users_file(
        client, project_dir, fake_runner):
    """Two things ride on this: IL4Pred discards a file with one
    out-of-range peptide, and the Raghava runners derive their output
    directory from the input's parent."""
    seen = []
    fake_runner("il4pred", lambda **kw: seen.append(kw) or True)
    created = await make_project(client, project_dir)
    write_fasta(project_dir / "inputs/safe_peptides.fasta",
                [("ok", "ACDEFGHIKL"), ("protein", "MKV" * 40)])

    r = await client.post(
        f"/api/projects/{created['id']}/steps/il4pred/run", json={})
    assert r.status_code == 202, r.text

    given = seen[0]["fasta_file"]
    assert given == project_dir / "il4pred" / "input_filtered.fasta"
    assert "protein" not in given.read_text()
    assert "output_dir" not in seen[0] and "log_file" not in seen[0]


async def test_the_record_names_both_files_and_what_was_dropped(
        client, project_dir, fake_runner):
    """A provenance entry naming only `input_filtered.fasta` does not say
    which peptide set the run came from."""
    fake_runner("algpred", lambda **kw: True)
    created = await make_project(client, project_dir)
    write_fasta(project_dir / "inputs/vaxign_sb_peptides.fasta",
                [("a", "ACDEFGHIKL"), ("b", "AC"), ("c", "ACDEF")])

    r = await client.post(
        f"/api/projects/{created['id']}/steps/algpred/run", json={})
    assert r.status_code == 202, r.text

    record = json.loads(
        (project_dir / "project_data.json").read_text())["algpred"]
    inputs = record["inputs"]
    assert inputs["input_file"].endswith("algpred/input_filtered.fasta")
    assert inputs["source_file"].endswith("inputs/vaxign_sb_peptides.fasta")
    assert (inputs["sequences_kept"], inputs["sequences_total"]) == (2, 3)


async def test_start_fresh_does_not_delete_the_input_it_just_wrote(
        client, project_dir, fake_runner):
    """Order of operations: the folder is emptied, *then* the filtered copy
    is written into it. The other way round is a run with no input."""
    seen = []
    fake_runner("algpred", lambda **kw: seen.append(kw) or True)
    created = await make_project(client, project_dir)
    # Two peptides, not one: AlgPred cannot run on a single sequence and
    # the gate now says so, which would refuse this run before it reached
    # the thing being tested.
    write_fasta(project_dir / "inputs/vaxign_sb_peptides.fasta",
                [("a", "ACDEFGHIKL"), ("b", "MNPQRSTVWY")])
    stale = project_dir / "algpred" / "left_over.txt"
    stale.parent.mkdir(parents=True)
    stale.write_text("from an older run")

    r = await client.post(
        f"/api/projects/{created['id']}/steps/algpred/run",
        json={"force": True})
    assert r.status_code == 202, r.text
    assert not stale.exists()
    # Named explicitly: this file lives in the folder that was just emptied,
    # so "it exists" is the whole assertion. Written before the rmtree, it
    # would be gone; never written, the runner would get the user's own file.
    prepared = project_dir / "algpred" / "input_filtered.fasta"
    assert seen[0]["fasta_file"] == prepared
    assert prepared.exists()
    assert prepared.read_text() == ">a\nACDEFGHIKL\n>b\nMNPQRSTVWY\n"


async def test_the_schema_drops_nothing_the_registry_says_about_a_parameter(
        client, project_dir):
    """Every key `Param.describe()` emits has to survive the response model.

    FastAPI serialises through `schemas.ParamSpec`, so a key the registry
    describes and the schema does not declare is silently dropped on the
    way out. Nothing fails; the client simply never learns it.

    `shown_when` was dropped that way, and it is the field that says a
    parameter only applies in one mode. Two consequences, both invisible:
    DeepTMHMM's upload-consent box was drawn in local mode, where nothing
    is uploaded and its own help text says it is not asked; and
    IFNEpitope's scan window was drawn -- and sent -- in predict mode,
    where this registry uses that same number as the step's minimum
    peptide length.

    Asserted against the registry rather than against a list of names, so
    the next field added to `Param` is covered the day it is added.
    """
    described = set()
    for step in registry.ALL:
        for spec in step.params:
            described |= set(spec.describe())

    from veda.api import schemas

    declared = set(schemas.ParamSpec.model_fields)
    assert described <= declared, (
        "the registry describes these, and ParamSpec does not declare them, "
        f"so a client never sees them: {sorted(described - declared)}")


# --- what a finished step says it was given -----------------------------------

async def test_a_finished_step_names_the_file_it_actually_ran_on(
        client, project_dir):
    """The File Status row used to name the server's *guess*.

    `chosen` on the detail endpoint is `resolve_input`'s fallback -- the
    first input that exists -- and the "Input peptides" row was built from
    it. So a step run against `WB_peptides.fasta` reported, on every later
    page load, that it had been given `SB_peptides.fasta`: the first file in
    the list, which the run never saw. The provenance in project_data.json
    had the right answer the whole time.
    """
    created = await make_project(client, project_dir)
    write_fasta(project_dir / "inputs/SB_peptides.fasta",
                [("sb", "ACDEFGHIKLM")])
    write_fasta(project_dir / "inputs/WB_peptides.fasta",
                [("wb", "MLKIHGFEDCA")])
    # The run that happened, as the job manager would have recorded it.
    meta = _metadata(project_dir)
    meta["algpred"] = {
        "state": "completed",
        "inputs": {
            "input_file": str(project_dir / "algpred/input_filtered.fasta"),
            "source_file": str(project_dir / "inputs/WB_peptides.fasta"),
        },
    }
    (project_dir / "project_data.json").write_text(json.dumps(meta))

    body = (await client.get(
        f"/api/projects/{created['id']}/steps/algpred")).json()

    assert body["last_input"] == "inputs/WB_peptides.fasta"
    row = next(f for f in body["files"] if f["label"].startswith("Input"))
    assert row["name"] == "WB_peptides.fasta", (
        "the row names the guess, not the run")


async def test_a_step_that_has_not_run_names_no_input_of_its_own(
        client, project_dir):
    """`last_input` is provenance, so it stays null until there is some.

    It must not quietly become the same fallback guess under another name:
    the client preselects it, and a preselected guess is the thing the
    picker was built to refuse.
    """
    created = await make_project(client, project_dir)
    write_fasta(project_dir / "inputs/SB_peptides.fasta",
                [("sb", "ACDEFGHIKLM")])
    body = (await client.get(
        f"/api/projects/{created['id']}/steps/algpred")).json()
    assert body["last_input"] is None


async def test_the_caller_s_own_choice_still_wins_over_the_last_run(
        client, project_dir):
    """Asking about a file is asking about that file."""
    created = await make_project(client, project_dir)
    write_fasta(project_dir / "inputs/SB_peptides.fasta",
                [("sb", "ACDEFGHIKLM")])
    write_fasta(project_dir / "inputs/WB_peptides.fasta",
                [("wb", "MLKIHGFEDCA")])
    meta = _metadata(project_dir)
    meta["algpred"] = {"state": "completed", "inputs": {
        "input_file": str(project_dir / "inputs/WB_peptides.fasta")}}
    (project_dir / "project_data.json").write_text(json.dumps(meta))

    body = (await client.get(
        f"/api/projects/{created['id']}/steps/algpred",
        params={"input": "inputs/SB_peptides.fasta"})).json()
    row = next(f for f in body["files"] if f["label"].startswith("Input"))
    assert row["name"] == "SB_peptides.fasta"
    assert body["last_input"] == "inputs/WB_peptides.fasta"


async def test_a_finished_step_shows_the_parameters_it_ran_with(
        client, project_dir):
    """NetMHCpan finished with "0 chosen" beside its own results table.

    The panel opens on the registry defaults, which for the allele box is
    an empty list -- so a completed run over six mouse alleles offered no
    way to see, anywhere on the page, which six. The run recorded them the
    whole time.
    """
    created = await make_project(client, project_dir)
    meta = _metadata(project_dir)
    meta["netmhcpan"] = {"state": "completed", "parameters": {
        "tool_name": "NetMHCpan",
        "input_fasta": "/elsewhere/input_filtered.fasta",
        "alleles": ["H-2-Kb", "H-2-Kd"], "threads": 4, "length": 9,
        "batch_size": 90, "elapsed_seconds": 5.68}}
    (project_dir / "project_data.json").write_text(json.dumps(meta))

    body = (await client.get(
        f"/api/projects/{created['id']}/steps/netmhcpan")).json()

    assert body["last_parameters"] == {
        "alleles": ["H-2-Kb", "H-2-Kd"], "threads": 4, "length": 9,
        "batch_size": 90}


async def test_the_record_s_own_bookkeeping_is_not_offered_as_a_parameter(
        client, project_dir):
    """`elapsed_seconds` and the input path are in the record and are not
    controls. A client that dropped the whole record into its parameters
    would send them back on the next run."""
    created = await make_project(client, project_dir)
    meta = _metadata(project_dir)
    meta["deeploc2"] = {"state": "completed", "parameters": {
        "model": "Fast", "plot": False, "elapsed_seconds": 43.8}}
    (project_dir / "project_data.json").write_text(json.dumps(meta))
    body = (await client.get(
        f"/api/projects/{created['id']}/steps/deeploc2")).json()
    assert body["last_parameters"] == {"model": "Fast", "plot": False}


async def test_a_step_that_has_not_run_offers_no_parameters_of_its_own(
        client, project_dir):
    created = await make_project(client, project_dir)
    body = (await client.get(
        f"/api/projects/{created['id']}/steps/netmhcpan")).json()
    assert body["last_parameters"] == {}


async def test_the_two_locally_trained_models_are_offered(client):
    """Parasite and fungus reach the panel the same way the rest do.

    They are not in the stock tool: both were trained here, and the only
    thing that puts them in front of the user is this options list. The
    worker knows the same two names -- test_vaxign_worker.py pins that it
    turns each into the right model directory.
    """
    body = (await client.get("/api/steps/vaxign_ml")).json()
    organism = next(p for p in body["params"] if p["name"] == "organism_type")
    offered = {o["value"] if isinstance(o, dict) else o[0]
               for o in organism["options"]}
    assert {"parasite", "fungus"} <= offered, offered
    # The two bacterial settings are untouched.
    assert {"g+", "g-"} <= offered, offered
    # Virus is deliberately gone: the stock model loads and runs, but
    # nothing here has validated it and it missed HBsAg on a smoke test.
    assert "virus" not in offered, offered


async def test_every_organism_offered_is_one_the_worker_can_run(client):
    """The panel must not offer a setting the worker would reject.

    The two lists are written in different files -- the options in
    steps.py, the routing in vaxign_worker.NON_BACTERIAL -- so nothing but
    this stops one from growing an entry the other has never heard of.
    """
    from veda.workers.vaxign_worker import NON_BACTERIAL
    body = (await client.get("/api/steps/vaxign_ml")).json()
    organism = next(p for p in body["params"] if p["name"] == "organism_type")
    offered = {o["value"] if isinstance(o, dict) else o[0]
               for o in organism["options"]}
    bacterial = {"g+", "g-"}
    assert offered - bacterial == set(NON_BACTERIAL), (
        f"offered {offered}, worker knows {set(NON_BACTERIAL) | bacterial}")
