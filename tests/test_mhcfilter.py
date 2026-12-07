"""The MHC filter: the most consequential write in the pipeline.

Steps 5 through 12 do not read NetMHC's output. They read
`inputs/SB_peptides.fasta` and its siblings, which this writes. A wrong
filter means nine steps run on the wrong peptides and every one of them
succeeds, so what these tests mostly check is that the filter refuses
clearly rather than guessing, and that a preview and a build cannot
disagree.

Fixtures are synthetic.
"""

import json

import pytest

from veda.services import filtering, mhcfilter


def hits(*rows):
    return [{"protein_id": p, "peptide": q, "allele": a,
             "affinity": aff, "rank": rank, "level": lvl}
            for p, q, a, aff, rank, lvl in rows]


#: Three peptides. AAA binds two alleles strongly, CCC one, DDD none.
CLASS_I = hits(
    ("P1", "AAAAAAAAA", "HLA-A01:01", 12.5, 0.10, "SB"),
    ("P1", "AAAAAAAAA", "HLA-A02:01", 20.0, 0.30, "SB"),
    ("P1", "AAAAAAAAA", "HLA-B07:02", 980.0, 3.40, ""),
    ("P1", "CCCCCCCCC", "HLA-A01:01", 44.0, 0.40, "SB"),
    ("P1", "CCCCCCCCC", "HLA-A02:01", 140.0, 1.20, "WB"),
    ("P2", "DDDDDDDDD", "HLA-A01:01", 2200.0, 9.90, ""),
)
CLASS_II = hits(
    ("P1", "AAAAAAAAA", "DRB1_0101", 60.0, 0.70, "SB"),
    ("P2", "DDDDDDDDD", "DRB1_0101", 300.0, 1.90, "WB"),
)

PROTEINS = {
    "sp|P1|ONE_TEST First test protein": "MKAAAAAAAAAGGCCCCCCCCCGG",
    "sp|P2|TWO_TEST Second test protein": "MKDDDDDDDDDGG",
}
PEPTIDES = {
    "sp|P1|ONE_TEST First test protein pep1": "AAAAAAAAA",
    "sp|P1|ONE_TEST First test protein pep2": "CCCCCCCCC",
    "sp|P2|TWO_TEST Second test protein pep1": "DDDDDDDDD",
}


@pytest.fixture
def project(tmp_path):
    """A project with both MHC results and the files the filter reads."""
    d = tmp_path / "proj"
    for tool, records in (("netmhcpan", CLASS_I), ("netmhciipan", CLASS_II)):
        (d / tool).mkdir(parents=True)
        (d / tool / "netmhc_results.json").write_text(json.dumps(records))
    (d / "master_proteins.fasta").write_text(
        "".join(f">{h}\n{s}\n" for h, s in PROTEINS.items()))
    (d / "peptide.fasta").write_text(
        "".join(f">{h}\n{s}\n" for h, s in PEPTIDES.items()))
    return d


ALL_LEVELS = ["SB", "WB", "NB"]


# --- refusing clearly ---------------------------------------------------------

def test_a_project_with_no_mhc_results_is_refused_with_what_to_do(tmp_path):
    d = tmp_path / "empty"
    d.mkdir()
    with pytest.raises(filtering.FilterError, match="Run NetMHCpan"):
        mhcfilter.preview(d, ["NetMHCpan"], ["SB"])


def test_a_filter_that_matches_nothing_does_not_write_empty_files(project):
    """Six empty FASTA files are worse than a refusal.

    The next nine steps would run on them without complaint.
    """
    with pytest.raises(filtering.FilterError, match="No peptides matched"):
        mhcfilter.build(project, ["NetMHCpan"], ["SB"],
                        use_promiscuity=True, promiscuity_threshold=99)
    assert not (project / "inputs").exists()


def test_an_impossible_filter_previews_as_zero_rather_than_refusing(project):
    """The asymmetry between preview and build is deliberate.

    "How many survive at four hundred alleles?" has an answer, and the
    answer is none. Refusing to say so would make the preview useless for
    exactly the question it exists to answer.

    `build` refuses the same filter, because six empty files are the harmful
    case: nine later steps would read them without complaint. See the test
    above.
    """
    out = mhcfilter.preview(project, ["NetMHCpan"], ["SB"],
                            use_promiscuity=True, promiscuity_threshold=400)
    assert out["n_selected"] == 0
    assert out["peptides"]["SB"] == 0
    assert out["n_peptides_scanned"] > 0      # it did read the results


def test_a_missing_source_is_named_rather_than_silently_skipped(project):
    (project / "netmhcpan" / "netmhc_results.json").unlink()
    out = mhcfilter.preview(project, ["NetMHCpan", "NetMHCIIpan"], ALL_LEVELS)
    assert any("NetMHCpan" in w for w in out["warnings"])
    assert out["sources_read"] == ["netmhciipan/netmhc_results.json"]


def test_class_two_is_not_mistaken_for_class_one(project):
    """"NetMHCIIpan" contains "pan" exactly as "NetMHCpan" does.

    A test on "pan" sends both to the class I folder, which would make the
    class II filter silently read class I's results.
    """
    assert filtering.tool_key("NetMHCIIpan") == "netmhciipan"
    assert filtering.tool_key("NetMHCpan") == "netmhcpan"
    out = mhcfilter.preview(project, ["NetMHCIIpan"], ALL_LEVELS)
    assert out["sources_read"] == ["netmhciipan/netmhc_results.json"]


# --- the preview cannot disagree with the build -------------------------------

def test_the_preview_writes_nothing(project):
    mhcfilter.preview(project, ["NetMHCpan"], ALL_LEVELS)
    assert not (project / "inputs").exists()


def test_the_preview_and_the_build_report_the_same_counts(project):
    """Same two functions, so a preview of 412 and a build of 400 cannot
    happen."""
    args = (project, ["NetMHCpan", "NetMHCIIpan"], ALL_LEVELS)
    preview = mhcfilter.preview(*args)
    built = mhcfilter.build(*args)
    assert preview["peptides"] == built["peptides"]


def test_the_counts_are_the_records_on_disk(project):
    built = mhcfilter.build(project, ["NetMHCpan"], ALL_LEVELS)
    for level, count in built["peptides"].items():
        path = project / "inputs" / f"{level}_peptides.fasta"
        if count:
            assert path.read_text().count(">") == count
        else:
            assert not path.exists()


# --- promiscuity --------------------------------------------------------------

def test_promiscuity_counts_alleles_within_the_level(project):
    """AAA is SB for two class I alleles; CCC for one.

    At a threshold of two, CCC is not in the SB set -- and is not demoted to
    WB either. It simply is not selected as a strong binder.
    """
    loose = mhcfilter.preview(project, ["NetMHCpan"], ["SB"])
    tight = mhcfilter.preview(project, ["NetMHCpan"], ["SB"],
                              use_promiscuity=True, promiscuity_threshold=2)
    assert loose["peptides"]["SB"] == 2
    assert tight["peptides"]["SB"] == 1


def test_reading_both_classes_makes_a_peptide_promiscuous_across_them(project):
    """AAA binds two class I alleles and one class II allele.

    Across both sources that is three, which is the only reason reading both
    is offered.
    """
    one = mhcfilter.preview(project, ["NetMHCpan"], ["SB"],
                            use_promiscuity=True, promiscuity_threshold=3)
    both = mhcfilter.preview(project, ["NetMHCpan", "NetMHCIIpan"], ["SB"],
                             use_promiscuity=True, promiscuity_threshold=3)
    assert one["peptides"]["SB"] == 0
    assert both["peptides"]["SB"] == 1


def test_the_ladder_shows_what_each_threshold_would_cost(project):
    out = mhcfilter.preview(project, ["NetMHCpan"], ["SB"])
    rungs = {r["threshold"]: r["peptides"]["SB"] for r in out["ladder"]}
    assert rungs[1] == 2 and rungs[2] == 1
    assert all(rungs[t] >= rungs[t + 1] for t in rungs if t + 1 in rungs)


def test_the_ladder_stops_once_nothing_survives(project):
    """It does not walk to the cap reporting zeros."""
    out = mhcfilter.preview(project, ["NetMHCpan"], ["SB"])
    assert out["ladder"][-1]["peptides"]["SB"] == 0
    assert len(out["ladder"]) < mhcfilter.LADDER_MAX


# --- what it writes -----------------------------------------------------------

def test_the_protein_sets_are_the_proteins_the_peptides_came_from(project):
    mhcfilter.build(project, ["NetMHCpan"], ["SB"])
    text = (project / "inputs" / "SB_proteins.fasta").read_text()
    assert "P1" in text
    # P2's only peptide is a non-binder, so it is not in the SB set.
    assert "P2" not in text


def test_the_summary_csv_is_reproducible(project):
    """Written twice, byte-identical.

    `summary_frame`'s sort is tie-broken on the peptide because pandas'
    default sort is not stable and numpy's introsort changed its permutation
    of equal keys between 1.x and 2.x. Without the tie-break this file
    differs between installs. See PORTED.md.
    """
    mhcfilter.build(project, ["NetMHCpan", "NetMHCIIpan"], ALL_LEVELS)
    first = (project / "inputs" / "mhc_filtered_summary.csv").read_bytes()
    mhcfilter.build(project, ["NetMHCpan", "NetMHCIIpan"], ALL_LEVELS)
    assert (project / "inputs" / "mhc_filtered_summary.csv").read_bytes() \
        == first


def test_the_summary_is_sorted_most_promiscuous_first_then_by_peptide(project):
    import csv

    mhcfilter.build(project, ["NetMHCpan", "NetMHCIIpan"], ALL_LEVELS)
    rows = list(csv.DictReader(
        (project / "inputs" / "mhc_filtered_summary.csv").open()))
    keys = [(-(int(r["SB_Allele_Count"]) + int(r["WB_Allele_Count"])),
             r["Peptide"]) for r in rows]
    assert keys == sorted(keys)


def test_the_filter_that_produced_the_files_is_recorded(project):
    mhcfilter.build(project, ["NetMHCpan"], ["SB", "WB"],
                    use_promiscuity=True, promiscuity_threshold=2)
    recorded = mhcfilter.state(project)["recorded"]
    assert recorded["mhc_sources"] == ["NetMHCpan"]
    assert recorded["use_promiscuity"] is True
    assert recorded["promiscuity_threshold"] == 2


def test_the_state_counts_records_without_reading_the_sequences(project):
    mhcfilter.build(project, ["NetMHCpan"], ALL_LEVELS)
    sets = mhcfilter.state(project)["sets"]
    assert sets["SB_peptides"]["n_records"] == 2
    assert sets["SB_peptides"]["present"] is True


def test_the_state_of_a_project_that_has_not_been_filtered_is_not_an_error(
        tmp_path):
    d = tmp_path / "fresh"
    d.mkdir()
    out = mhcfilter.state(d)
    assert out["recorded"] is None
    assert out["summary_csv"] is None
    assert all(not s["present"] for s in out["sets"].values())


def test_there_is_no_summary_page_before_there_is_a_summary(tmp_path):
    d = tmp_path / "fresh"
    d.mkdir()
    assert mhcfilter.summary_page(d) is None


def test_the_summary_page_is_the_csv_in_the_csv_order(project):
    mhcfilter.build(project, ["NetMHCpan"], ALL_LEVELS)
    page = mhcfilter.summary_page(project, limit=1)
    assert page["total"] == 3
    assert page["rows"][0]["S.No."] == 1
    assert "Peptide" in page["columns"]


# --- the annotation -----------------------------------------------------------

def test_a_project_whose_input_was_a_fasta_annotates_without_a_workbook(
        project):
    """Losing a Gene column is not a reason to refuse to build the sets."""
    assert mhcfilter._workbook(project) == (None, None)
    built = mhcfilter.build(project, ["NetMHCpan"], ["SB"])
    assert built["peptides"]["SB"] == 2


def test_a_recorded_upload_that_is_not_a_spreadsheet_is_not_read(project):
    """`build_peptide_protein_index` reads the workbook with pandas' Excel
    reader, so handing it a TSV would be an exception, not an annotation."""
    (project / "project_config.json").write_text(json.dumps(
        {"uploaded_filename": "export.tsv"}))
    (project / "export.tsv").write_text("Protein\tPeptide\n")
    assert mhcfilter._workbook(project) == (None, None)


def test_a_recorded_upload_cannot_name_a_file_outside_the_project(project):
    """The name comes out of a JSON file in the project folder, which is
    exactly as trustworthy as the folder."""
    (project / "project_config.json").write_text(json.dumps(
        {"uploaded_filename": "../../../etc/passwd.xlsx"}))
    workbook, _ = mhcfilter._workbook(project)
    assert workbook is None or project in workbook.parents
