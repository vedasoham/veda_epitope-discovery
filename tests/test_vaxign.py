"""Vaxign-ML's verdict, and the shortlist it narrows the peptides to.

The accession match is the part worth pinning. `SB_peptides.fasta` carries
UniProt-style headers -- `sp|P0DQD2|INLB_LISMN ...` -- and Vaxign-ML reports
the bare accession, so the match is on the second pipe-separated field. Get
that wrong in the generous direction and the shortlist silently contains
every strong binder, which is not visible in any count the user sees.
"""

import pytest

from veda.services import vaxign

RESULT = (
    "sample\tprediction\tprobability\n"
    "P0DQD2\t1\t0.91\n"
    "Q9HTH1\t1\t0.74\n"
    "P12345\t0\t0.12\n"
)

SB_FASTA = (
    ">sp|P0DQD2|INLB_LISMN Internalin B\nAAAAAAAAA\n"
    ">sp|P0DQD2|INLB_LISMN Internalin B\nCCCCCCCCC\n"
    ">sp|Q9HTH1|OTHER_TEST Another protein\nDDDDDDDDD\n"
    ">sp|P12345|NOTP_TEST Not protective\nEEEEEEEEE\n"
)


@pytest.fixture
def project(tmp_path):
    d = tmp_path / "proj"
    (d / "inputs").mkdir(parents=True)
    (d / "inputs" / "SB_peptides.fasta").write_text(SB_FASTA)
    (d / "vaxign").mkdir()
    (d / "vaxign" / "proteins.result.tsv").write_text(RESULT)
    return d


# --- finding the result file --------------------------------------------------

def test_the_result_is_found_rather_than_computed(project):
    """Its name is `{input stem}.result.tsv`, so the folder is the only
    thing that knows which input a finished run used."""
    found = vaxign.result_file(project / "vaxign")
    assert found is not None and found.name == "proteins.result.tsv"


def test_a_folder_with_no_result_is_a_none_not_a_guess(tmp_path):
    (tmp_path / "vaxign").mkdir()
    assert vaxign.result_file(tmp_path / "vaxign") is None
    assert vaxign.result_file(tmp_path / "never_ran") is None


def test_a_rerun_against_another_input_leaves_the_newest_winning(project):
    import os
    import time
    old = project / "vaxign" / "proteins.result.tsv"
    new = project / "vaxign" / "others.result.tsv"
    new.write_text(RESULT)
    os.utime(old, (time.time() - 600, time.time() - 600))
    assert vaxign.result_file(project / "vaxign").name == "others.result.tsv"


# --- the summary --------------------------------------------------------------

def test_the_protective_proteins_are_counted_and_named(project):
    out = vaxign.summarise(project / "vaxign" / "proteins.result.tsv")
    assert out["source"] == "results"
    assert out["n_candidates"] == 3
    assert out["n_protective"] == 2
    assert out["protective"] == ["P0DQD2", "Q9HTH1"]


def test_a_run_that_has_not_happened_says_none_rather_than_zero(tmp_path):
    out = vaxign.summarise(tmp_path / "nothing.tsv")
    assert out["source"] == "none" and out["n_protective"] == 0
    assert vaxign.summarise(None)["source"] == "none"


def test_a_prediction_column_of_strings_is_still_read(project):
    """The column has arrived as "1", 1 and 1.0 from different versions."""
    path = project / "vaxign" / "proteins.result.tsv"
    path.write_text("Sample\tPrediction\n P0DQD2 \t1.0\nP12345\t0.0\n")
    out = vaxign.summarise(path)
    assert out["n_protective"] == 1


def test_a_result_file_with_no_prediction_column_says_so(project):
    path = project / "vaxign" / "proteins.result.tsv"
    path.write_text("sample\tprobability\nP0DQD2\t0.91\n")
    out = vaxign.summarise(path)
    assert out["n_candidates"] == 1
    assert out["n_protective"] == 0
    assert "prediction" in out["note"]


def test_an_unreadable_result_file_is_reported_not_raised(project):
    path = project / "vaxign" / "proteins.result.tsv"
    path.write_bytes(b"\x00\x01\x02")
    out = vaxign.summarise(path)
    assert out["source"] == "none"


# --- the extraction -----------------------------------------------------------

def test_only_the_peptides_of_the_protective_proteins_are_kept(project):
    out = vaxign.extract_sb(project, ["P0DQD2", "Q9HTH1"])
    assert out["written"] is True
    assert out["n_extracted"] == 3
    text = (project / "inputs" / "vaxign_sb_peptides.fasta").read_text()
    assert "AAAAAAAAA" in text and "DDDDDDDDD" in text
    assert "EEEEEEEEE" not in text      # P12345 was not protective


def test_the_protective_list_can_be_read_from_the_result_file(project):
    """So a client need not fetch the summary first."""
    out = vaxign.extract_sb(project, None,
                            project / "vaxign" / "proteins.result.tsv")
    assert out["n_protective"] == 2 and out["n_extracted"] == 3


def test_the_records_keep_their_original_headers(project):
    vaxign.extract_sb(project, ["P0DQD2"])
    text = (project / "inputs" / "vaxign_sb_peptides.fasta").read_text()
    assert text.startswith(">sp|P0DQD2|INLB_LISMN Internalin B\nAAAAAAAAA\n")


def test_the_peptides_come_out_sorted(project):
    vaxign.extract_sb(project, ["P0DQD2", "Q9HTH1"])
    lines = (project / "inputs" / "vaxign_sb_peptides.fasta").read_text()
    seqs = [l for l in lines.splitlines() if not l.startswith(">")]
    assert seqs == sorted(seqs)


# --- the four ways it writes nothing, and says why ----------------------------

def test_no_protective_proteins_means_no_file(project):
    out = vaxign.extract_sb(project, [])
    assert out["written"] is False
    assert "nothing to extract" in out["note"]
    assert not (project / "inputs" / "vaxign_sb_peptides.fasta").exists()


def test_a_missing_sb_file_says_to_build_the_filtered_sets(project):
    (project / "inputs" / "SB_peptides.fasta").unlink()
    out = vaxign.extract_sb(project, ["P0DQD2"])
    assert out["written"] is False
    assert "filtered sets" in out["note"]


def test_protective_proteins_with_no_strong_binders_write_no_file(project):
    """An empty shortlist file would be worse than none: the next step
    would run on it without complaint."""
    out = vaxign.extract_sb(project, ["Q0NOTHERE"])
    assert out["written"] is False
    assert "None of the strong-binding peptides" in out["note"]
    assert not (project / "inputs" / "vaxign_sb_peptides.fasta").exists()


def test_a_header_with_no_accession_contributes_nothing(project):
    """The safe direction: a shortlist that is too short is visible, one
    that quietly holds every peptide is not."""
    (project / "inputs" / "SB_peptides.fasta").write_text(
        ">AAAAAAAAA\nAAAAAAAAA\n>CCCCCCCCC\nCCCCCCCCC\n")
    out = vaxign.extract_sb(project, ["P0DQD2"])
    assert out["n_extracted"] == 0 and out["written"] is False


def test_the_extraction_is_recorded(project):
    import json

    vaxign.extract_sb(project, ["P0DQD2"])
    meta = json.loads((project / "project_data.json").read_text())
    entry = meta["vaxign_sb_extraction"]
    assert entry["parameters"]["extracted_peptides_count"] == 2
    assert entry["parameters"]["protective_proteins_count"] == 1
