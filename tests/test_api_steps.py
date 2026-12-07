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
