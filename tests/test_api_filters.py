"""The filter endpoints, and Vaxign-ML's shortlist.

These are not steps: they start no subprocess. They read what the tools
produced and write the files the next tools consume, which is why they are
reachable at all -- Streamlit had them as buttons inside two step pages.

What matters here is that the preview is a separate endpoint from the build
rather than a flag on it. `POST /filters/mhc` overwrites six FASTA files
that nine later steps read, so "what would this select" has to be answerable
without pressing it.
"""

import json

import pytest


async def make_project(client, directory, name="Filtered"):
    r = await client.post("/api/projects",
                          json={"name": name, "directory": str(directory)})
    assert r.status_code == 201, r.text
    return r.json()


def hits(*rows):
    return [{"protein_id": p, "peptide": q, "allele": a,
             "affinity": aff, "rank": rank, "level": lvl}
            for p, q, a, aff, rank, lvl in rows]


CLASS_I = hits(
    ("P1", "AAAAAAAAA", "HLA-A01:01", 12.5, 0.10, "SB"),
    ("P1", "AAAAAAAAA", "HLA-A02:01", 20.0, 0.30, "SB"),
    ("P1", "CCCCCCCCC", "HLA-A01:01", 44.0, 0.40, "SB"),
    ("P1", "CCCCCCCCC", "HLA-A02:01", 140.0, 1.20, "WB"),
    ("P2", "DDDDDDDDD", "HLA-A01:01", 2200.0, 9.90, ""),
)


def stage(project_dir):
    (project_dir / "netmhcpan").mkdir(parents=True, exist_ok=True)
    (project_dir / "netmhcpan" / "netmhc_results.json").write_text(
        json.dumps(CLASS_I))
    (project_dir / "master_proteins.fasta").write_text(
        ">sp|P1|ONE_TEST First\nMKAAAAAAAAAGGCCCCCCCCCGG\n"
        ">sp|P2|TWO_TEST Second\nMKDDDDDDDDDGG\n")
    (project_dir / "peptide.fasta").write_text(
        ">sp|P1|ONE_TEST First pep1\nAAAAAAAAA\n"
        ">sp|P1|ONE_TEST First pep2\nCCCCCCCCC\n"
        ">sp|P2|TWO_TEST Second pep1\nDDDDDDDDD\n")


ALL_LEVELS = ["SB", "WB", "NB"]


# --- the preview --------------------------------------------------------------

async def test_the_preview_answers_without_writing_anything(
        client, project_dir):
    project = await make_project(client, project_dir)
    stage(project_dir)
    r = await client.post(
        f"/api/projects/{project['id']}/filters/mhc/preview",
        json={"sources": ["NetMHCpan"], "binding_types": ALL_LEVELS})
    assert r.status_code == 200
    assert r.json()["peptides"] == {"SB": 2, "WB": 1, "NB": 1}
    assert not (project_dir / "inputs").exists()


async def test_the_preview_carries_a_ladder_for_the_threshold_control(
        client, project_dir):
    """So the slider can say "3 alleles: 412 peptides" rather than "3"."""
    project = await make_project(client, project_dir)
    stage(project_dir)
    body = (await client.post(
        f"/api/projects/{project['id']}/filters/mhc/preview",
        json={"sources": ["NetMHCpan"], "binding_types": ["SB"]})).json()
    rungs = {r["threshold"]: r["peptides"]["SB"] for r in body["ladder"]}
    assert rungs[1] == 2 and rungs[2] == 1 and rungs[3] == 0


async def test_a_project_with_no_results_is_422_with_what_to_run(
        client, project_dir):
    project = await make_project(client, project_dir)
    r = await client.post(
        f"/api/projects/{project['id']}/filters/mhc/preview",
        json={"sources": ["NetMHCpan"], "binding_types": ["SB"]})
    assert r.status_code == 422
    assert "Run NetMHCpan" in r.json()["detail"]


async def test_a_request_with_no_sources_is_refused_by_the_schema(
        client, project_dir):
    project = await make_project(client, project_dir)
    r = await client.post(
        f"/api/projects/{project['id']}/filters/mhc/preview",
        json={"sources": [], "binding_types": ["SB"]})
    assert r.status_code == 422


async def test_the_streamlit_labels_are_accepted_as_well_as_the_codes(
        client, project_dir):
    """Every project folder on disk was written by a page that spoke them."""
    project = await make_project(client, project_dir)
    stage(project_dir)
    url = f"/api/projects/{project['id']}/filters/mhc/preview"
    codes = (await client.post(url, json={
        "sources": ["NetMHCpan"], "binding_types": ["SB", "WB"]})).json()
    labels = (await client.post(url, json={
        "sources": ["NetMHCpan"],
        "binding_types": ["Strong Binders (SB)", "Weak Binders (WB)"]})).json()
    assert codes["peptides"] == labels["peptides"]


# --- the build ----------------------------------------------------------------

async def test_the_build_is_a_201_and_writes_the_sets(client, project_dir):
    project = await make_project(client, project_dir)
    stage(project_dir)
    r = await client.post(
        f"/api/projects/{project['id']}/filters/mhc",
        json={"sources": ["NetMHCpan"], "binding_types": ALL_LEVELS})
    assert r.status_code == 201
    body = r.json()
    assert body["peptides"] == {"SB": 2, "WB": 1, "NB": 1}
    assert body["proteins"]["SB"] == 1
    for level in ALL_LEVELS:
        assert (project_dir / "inputs" / f"{level}_peptides.fasta").is_file()


async def test_the_build_matches_its_own_preview(client, project_dir):
    project = await make_project(client, project_dir)
    stage(project_dir)
    req = {"sources": ["NetMHCpan"], "binding_types": ALL_LEVELS,
           "use_promiscuity": True, "promiscuity_threshold": 2}
    base = f"/api/projects/{project['id']}/filters/mhc"
    preview = (await client.post(base + "/preview", json=req)).json()
    built = (await client.post(base, json=req)).json()
    assert preview["peptides"] == built["peptides"]


async def test_a_filter_matching_nothing_is_422_and_writes_no_files(
        client, project_dir):
    project = await make_project(client, project_dir)
    stage(project_dir)
    r = await client.post(
        f"/api/projects/{project['id']}/filters/mhc",
        json={"sources": ["NetMHCpan"], "binding_types": ["SB"],
              "use_promiscuity": True, "promiscuity_threshold": 99})
    assert r.status_code == 422
    assert "No peptides matched" in r.json()["detail"]
    assert not (project_dir / "inputs").exists()


# --- the state ----------------------------------------------------------------

async def test_the_state_of_an_unfiltered_project_is_not_an_error(
        client, project_dir):
    project = await make_project(client, project_dir)
    body = (await client.get(
        f"/api/projects/{project['id']}/filters/mhc")).json()
    assert body["recorded"] is None
    assert all(not s["present"] for s in body["sets"].values())
    assert [s["source"] for s in body["sources"]] == [
        "NetMHCpan", "NetMHCIIpan"]


async def test_the_state_reports_the_filter_that_produced_the_files(
        client, project_dir):
    project = await make_project(client, project_dir)
    stage(project_dir)
    base = f"/api/projects/{project['id']}/filters/mhc"
    await client.post(base, json={
        "sources": ["NetMHCpan"], "binding_types": ["SB"],
        "use_promiscuity": True, "promiscuity_threshold": 2})
    body = (await client.get(base)).json()
    assert body["recorded"]["promiscuity_threshold"] == 2
    assert body["sets"]["SB_peptides"]["n_records"] == 1


# --- the promiscuity table ----------------------------------------------------

async def test_there_is_no_table_before_there_is_a_filter(client, project_dir):
    project = await make_project(client, project_dir)
    r = await client.get(
        f"/api/projects/{project['id']}/filters/mhc/summary")
    assert r.status_code == 404
    assert "/filters/mhc" in r.json()["detail"]


async def test_the_table_is_the_csv_in_the_csv_order(client, project_dir):
    project = await make_project(client, project_dir)
    stage(project_dir)
    base = f"/api/projects/{project['id']}/filters/mhc"
    await client.post(base, json={"sources": ["NetMHCpan"],
                                  "binding_types": ALL_LEVELS})
    body = (await client.get(base + "/summary", params={"limit": 2})).json()
    assert body["total"] == 3      # three distinct peptides, five predictions
    assert body["rows"][0]["S.No."] == 1
    keys = [(-(r["SB_Allele_Count"] + r["WB_Allele_Count"]), r["Peptide"])
            for r in body["rows"]]
    assert keys == sorted(keys)


# --- Vaxign-ML ----------------------------------------------------------------

def stage_vaxign(project_dir):
    (project_dir / "vaxign").mkdir(parents=True, exist_ok=True)
    (project_dir / "vaxign" / "proteins.result.tsv").write_text(
        "sample\tprediction\nP1\t1\nP2\t0\n")


async def test_the_antigen_summary_names_the_protective_proteins(
        client, project_dir):
    project = await make_project(client, project_dir)
    stage_vaxign(project_dir)
    body = (await client.get(
        f"/api/projects/{project['id']}/steps/vaxign_ml/antigens")).json()
    assert body["source"] == "results"
    assert body["n_candidates"] == 2 and body["protective"] == ["P1"]


async def test_an_antigen_summary_before_the_run_is_not_a_404(
        client, project_dir):
    """The panel has to render before the step has ever been run.

    `steps.result_path` refuses to name Vaxign-ML's output without being
    told which input was used, so this endpoint finds the file instead --
    and finding nothing is an answer, not an error.
    """
    project = await make_project(client, project_dir)
    body = (await client.get(
        f"/api/projects/{project['id']}/steps/vaxign_ml/antigens")).json()
    assert body["source"] == "none" and body["n_protective"] == 0


async def test_the_extraction_narrows_the_strong_binders(client, project_dir):
    project = await make_project(client, project_dir)
    stage(project_dir)
    stage_vaxign(project_dir)
    base = f"/api/projects/{project['id']}"
    await client.post(base + "/filters/mhc",
                      json={"sources": ["NetMHCpan"], "binding_types": ["SB"]})
    body = (await client.post(
        base + "/steps/vaxign_ml/antigens/extract", json={})).json()
    assert body["written"] is True
    assert body["n_extracted"] == 2        # P1's two strong binders
    text = (project_dir / "inputs" / "vaxign_sb_peptides.fasta").read_text()
    assert "AAAAAAAAA" in text and "CCCCCCCCC" in text


async def test_extracting_with_nothing_to_extract_is_200_with_a_reason(
        client, project_dir):
    """`written: false` is a normal outcome. A status code that flipped
    between the two would make a client branch on the wrong thing."""
    project = await make_project(client, project_dir)
    r = await client.post(
        f"/api/projects/{project['id']}/steps/vaxign_ml/antigens/extract",
        json={})
    assert r.status_code == 200
    body = r.json()
    assert body["written"] is False and body["note"]


async def test_the_caller_can_name_the_protective_proteins_itself(
        client, project_dir):
    project = await make_project(client, project_dir)
    stage(project_dir)
    stage_vaxign(project_dir)
    base = f"/api/projects/{project['id']}"
    await client.post(base + "/filters/mhc",
                      json={"sources": ["NetMHCpan"], "binding_types": ["SB"]})
    body = (await client.post(base + "/steps/vaxign_ml/antigens/extract",
                              json={"protective": ["P2"]})).json()
    # P2's only peptide is a non-binder, so it is in no SB set.
    assert body["written"] is False


# --- the safety intersection --------------------------------------------------

def safety_results(root, algpred_rows, toxinpred_rows):
    """The two result CSVs, with the column names each tool really writes."""
    import csv as _csv

    def write(path, header, rows):
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", newline="") as handle:
            writer = _csv.writer(handle)
            writer.writerow(header)
            writer.writerows(rows)

    write(root / "algpred/algpred/algpred_results.csv",
          ["Subject", "Prediction"], algpred_rows)
    write(root / "toxinpred/toxinpred/toxinpred_results.csv",
          ["ID", "Prediction"], toxinpred_rows)


def peptides(root, records):
    path = root / "inputs/vaxign_sb_peptides.fasta"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f">{h}\n{s}\n" for h, s in records))


async def test_the_card_reads_both_tools_without_writing_anything(
        client, project_dir):
    created = await make_project(client, project_dir)
    peptides(project_dir, [("p1", "ACDEFGHIKL"), ("p2", "MNPQRSTVWY")])
    safety_results(project_dir,
                   [["p1", "Non-Allergen"], ["p2", "Non-Allergen"]],
                   [["p1", "Non-Toxin"], ["p2", "Toxin"]])

    body = (await client.get(
        f"/api/projects/{created['id']}/filters/safety")).json()
    assert body["algpred"]["safe"] == 2
    assert body["toxinpred"]["safe"] == 1
    assert body["both"] == 1
    assert body["ready"] is True
    assert body["existing"] is None
    assert not (project_dir / "inputs/safe_peptides.fasta").exists()


async def test_a_tool_that_cleared_nothing_still_reads_as_having_run(
        client, project_dir):
    created = await make_project(client, project_dir)
    peptides(project_dir, [("p1", "ACDEFGHIKL")])
    safety_results(project_dir, [["p1", "Allergen"]], [["p1", "Non-Toxin"]])

    body = (await client.get(
        f"/api/projects/{created['id']}/filters/safety")).json()
    assert body["algpred"]["present"] is True
    assert (body["algpred"]["safe"], body["both"]) == (0, 0)
    assert body["ready"] is True


async def test_building_writes_the_peptides_and_their_proteins(
        client, project_dir):
    created = await make_project(client, project_dir)
    peptides(project_dir, [("p1", "ACDEFGHIKL"), ("p2", "MNPQRSTVWY")])
    (project_dir / "inputs/SB_proteins.fasta").write_text(
        ">prot1\nXXXACDEFGHIKLXXX\n>prot2\nZZZZZZZZZZ\n")
    safety_results(project_dir,
                   [["p1", "Non-Allergen"], ["p2", "Non-Allergen"]],
                   [["p1", "Non-Toxin"], ["p2", "Toxin"]])

    r = await client.post(f"/api/projects/{created['id']}/filters/safety")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["peptides"]["n"] == 1
    assert body["peptides"]["source"] == "inputs/vaxign_sb_peptides.fasta"
    assert body["proteins"]["n"] == 1
    assert body["unresolved"] == []
    assert (project_dir / "inputs/safe_peptides.fasta").read_text() == (
        ">p1\nACDEFGHIKL\n")


async def test_the_built_file_then_shows_up_in_the_card(client, project_dir):
    created = await make_project(client, project_dir)
    peptides(project_dir, [("p1", "ACDEFGHIKL")])
    safety_results(project_dir, [["p1", "Non-Allergen"]], [["p1", "Non-Toxin"]])
    await client.post(f"/api/projects/{created['id']}/filters/safety")

    body = (await client.get(
        f"/api/projects/{created['id']}/filters/safety")).json()
    assert body["existing"]["n_peptides"] == 1
    assert body["existing"]["path"] == "inputs/safe_peptides.fasta"


async def test_the_three_refusals_are_422_with_three_different_reasons(
        client, project_dir):
    created = await make_project(client, project_dir)
    url = f"/api/projects/{created['id']}/filters/safety"

    # 1. Nothing has run.
    r = await client.post(url)
    assert r.status_code == 422
    assert "step 8 and step 9" in r.json()["detail"]

    # 2. Both ran; nothing passed both.
    peptides(project_dir, [("p1", "ACDEFGHIKL")])
    safety_results(project_dir, [["p1", "Allergen"]], [["p1", "Non-Toxin"]])
    r = await client.post(url)
    assert r.status_code == 422
    assert "AlgPred cleared 0 of 1" in r.json()["detail"]

    # 3. They agree, but there is no FASTA to resolve the ids against.
    safety_results(project_dir, [["p1", "Non-Allergen"]],
                   [["p1", "Non-Toxin"]])
    (project_dir / "inputs/vaxign_sb_peptides.fasta").unlink()
    r = await client.post(url)
    assert r.status_code == 422
    assert "inputs/vaxign_peptides.fasta" in r.json()["detail"]


async def test_the_step_that_reads_this_file_offers_it_first(client,
                                                            project_dir):
    """Steps 10, 11 and 12 all list `inputs/safe_peptides.fasta` first, so
    building it changes what they will run on without anyone choosing."""
    created = await make_project(client, project_dir)
    peptides(project_dir, [("p1", "ACDEFGHIKL")])
    safety_results(project_dir, [["p1", "Non-Allergen"]], [["p1", "Non-Toxin"]])
    await client.post(f"/api/projects/{created['id']}/filters/safety")

    for key in ("il2pred", "il4pred", "ifnepitope"):
        body = (await client.get(
            f"/api/projects/{created['id']}/steps/{key}")).json()
        assert body["inputs"][0] == "inputs/safe_peptides.fasta"
        assert body["chosen_input"].endswith("inputs/safe_peptides.fasta")
