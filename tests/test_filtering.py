"""The Step 5 set builder, extracted from main.py into services/filtering.py.

The fixture peptides are chosen so that class I and class II disagree:
SYNPEPTID is a strong binder for two class I alleles and absent from the
class II results, KLASSIIPEPTIDE is a strong binder for two class II alleles
and absent from class I. Any confusion between the two shows up as a
difference in the sets, which is what the first test here is for.
"""

import json

import pytest

from backend import parsers
from backend.services import filtering


@pytest.fixture
def project(tmp_path, fixtures):
    """An intermediate directory holding both classes' parsed results."""
    root = tmp_path / "intermediate"
    for sub, fixture in (("netmhcpan", "netmhcpan_out.txt"),
                         ("netmhciipan", "netmhciipan_out.txt")):
        d = root / sub
        d.mkdir(parents=True)
        records = parsers.parse_netmhc_output(fixtures / fixture)
        (d / "netmhc_results.json").write_text(json.dumps(records))

    (root / "master_proteins.fasta").write_text(
        ">SYNTH001 synthetic protein one\n"
        "MGSSHHHHHHSYNPEPTIDGGVLKSLEEAQYKLDEFG\n"
        ">SYNTH002 synthetic protein two\n"
        "MKWVTFISLLFLFSSAYSKLASSIIPEPTIDEVKDTYFAELRM\n"
        ">SYNTH003 unrelated\n"
        "MAAAAAAGGGGGGCCCCCWWWWW\n"
    )
    return root


# --- the bug this module was extracted to fix -------------------------------

@pytest.mark.parametrize("source, expected", [
    ("NetMHCpan", "netmhcpan"),
    ("NetMHCIIpan", "netmhciipan"),
    ("netmhciipan", "netmhciipan"),
    ("NETMHCIIPAN", "netmhciipan"),
])
def test_tool_key_distinguishes_the_two_tools(source, expected):
    """Both names contain "pan"; only one contains "ii"."""
    assert filtering.tool_key(source) == expected


def test_class_ii_source_reads_class_ii_results(project):
    report = filtering.build_sets(project, ["NetMHCIIpan"],
                                  ["Strong Binders (SB)"])
    sb = (project / "inputs" / "SB_peptides.fasta").read_text()

    assert "KLASSIIPEPTIDE" in sb        # the class II strong binder
    assert "SYNPEPTID" not in sb         # the class I one must not appear
    assert report.sources_read == ["netmhciipan/netmhc_results.json"]


def test_both_sources_union_their_peptides(project):
    filtering.build_sets(project, ["NetMHCpan", "NetMHCIIpan"],
                         ["Strong Binders (SB)"])
    sb = (project / "inputs" / "SB_peptides.fasta").read_text()
    assert "SYNPEPTID" in sb
    assert "KLASSIIPEPTIDE" in sb


# --- selection --------------------------------------------------------------

def test_binding_types_select_which_files_are_written(project):
    report = filtering.build_sets(project, ["NetMHCpan"],
                                  ["Strong Binders (SB)"])
    assert report.peptides["SB"] > 0
    assert report.peptides["WB"] == 0
    assert not (project / "inputs" / "WB_peptides.fasta").exists()


def test_bare_level_codes_are_accepted_too(project):
    """An API caller should not have to know the multiselect's wording."""
    a = filtering.build_sets(project, ["NetMHCpan"], ["SB"])
    b = filtering.build_sets(project, ["NetMHCpan"], ["Strong Binders (SB)"])
    assert a.peptides == b.peptides


def test_promiscuity_threshold_counts_alleles_within_a_level(project):
    """SYNPEPTID is SB for two class I alleles; GGVLKSLEE for one."""
    loose = filtering.build_sets(project, ["NetMHCpan"], ["SB"])
    strict = filtering.build_sets(project, ["NetMHCpan"], ["SB"],
                                  use_promiscuity=True,
                                  promiscuity_threshold=2)
    assert loose.peptides["SB"] == 2
    assert strict.peptides["SB"] == 1
    assert "SYNPEPTID" in (project / "inputs" / "SB_peptides.fasta").read_text()


def test_nothing_matching_is_an_error_not_an_empty_run(project):
    with pytest.raises(filtering.FilterError):
        filtering.build_sets(project, ["NetMHCpan"], ["SB"],
                             use_promiscuity=True, promiscuity_threshold=99)


def test_missing_source_is_a_warning_not_a_failure(project, tmp_path):
    (project / "netmhciipan" / "netmhc_results.json").unlink()
    report = filtering.build_sets(project, ["NetMHCpan", "NetMHCIIpan"], ["SB"])
    assert report.peptides["SB"] > 0
    assert any("NetMHCIIpan" in w for w in report.warnings)


def test_no_sources_at_all_is_an_error(tmp_path):
    with pytest.raises(filtering.FilterError):
        filtering.build_sets(tmp_path, ["NetMHCpan"], ["SB"])


# --- protein sets -----------------------------------------------------------

def test_proteins_are_those_containing_a_chosen_peptide(project):
    report = filtering.build_sets(project, ["NetMHCpan", "NetMHCIIpan"], ["SB"])
    proteins = (project / "inputs" / "SB_proteins.fasta").read_text()

    assert "SYNTH001" in proteins          # contains SYNPEPTID
    assert "SYNTH002" in proteins          # contains KLASSIIPEPTIDE
    assert "SYNTH003" not in proteins      # contains neither
    assert report.proteins["SB"] == 2


def test_each_protein_appears_once_however_many_peptides_match(project):
    """SYNTH001 holds SYNPEPTID and GGVLKSLEE, both strong binders."""
    filtering.build_sets(project, ["NetMHCpan"], ["SB"])
    text = (project / "inputs" / "SB_proteins.fasta").read_text()
    assert text.count(">SYNTH001") == 1


def test_absent_master_fasta_is_survivable(project):
    (project / "master_proteins.fasta").unlink()
    report = filtering.build_sets(project, ["NetMHCpan"], ["SB"])
    assert report.peptides["SB"] > 0
    assert report.proteins["SB"] == 0


# --- the summary CSV --------------------------------------------------------

def test_summary_csv_has_a_row_per_selected_peptide(project):
    import pandas as pd
    report = filtering.build_sets(project, ["NetMHCpan", "NetMHCIIpan"],
                                  ["SB", "WB"])
    frame = pd.read_csv(report.summary_csv)

    assert len(frame) == report.total_peptides
    assert list(frame["S.No."]) == list(range(1, 1 + len(frame)))
    assert {"Peptide", "Binding_Levels", "SB_Allele_Count",
            "SB_Allele_List", "UniProt_ID"} <= set(frame.columns)


def test_summary_is_ordered_by_promiscuity(project):
    import pandas as pd
    report = filtering.build_sets(project, ["NetMHCpan"], ["SB", "WB"])
    frame = pd.read_csv(report.summary_csv)
    totals = frame["SB_Allele_Count"] + frame["WB_Allele_Count"]
    assert list(totals) == sorted(totals, reverse=True)


def test_annotations_reach_the_fasta_headers_and_the_csv(project):
    import pandas as pd

    def annotate(wanted):
        return {seq: {"headers": [f"sp|P0{i:04d}|SYNTH_{i}"],
                      "uniprot_ids": [f"P0{i:04d}"],
                      "accessions": [f"P0{i:04d}"],
                      "entries": [f"SYNTH_{i}"],
                      "genes": ["synA"],
                      "descriptions": ["Synthetic protein"],
                      "proteins": [f"P0{i:04d}"]}
                for i, seq in enumerate(sorted(wanted))}

    report = filtering.build_sets(project, ["NetMHCpan"], ["SB"],
                                  annotate=annotate)
    fasta = (project / "inputs" / "SB_peptides.fasta").read_text()
    assert "sp|P0" in fasta                 # header used, not the bare peptide

    frame = pd.read_csv(report.summary_csv)
    assert frame["UniProt_ID"].notna().all()
    # Header_Accession is left blank when it would merely repeat UniProt_ID.
    assert frame["Header_Accession"].isna().all()


def test_report_lists_what_it_wrote(project):
    report = filtering.build_sets(project, ["NetMHCpan"], ["SB", "WB"])
    for name, path in report.written.items():
        assert path.exists(), name
    assert "SB_peptides" in report.written
    assert "SB_proteins" in report.written


def test_the_summary_is_byte_reproducible():
    """Same inputs, same file -- so a diff of two runs means a real change.

    The rows are sorted by binding-event count, which ties often; before
    `sorted(selected)` the ties fell in set-iteration order and the CSV
    differed between processes for identical inputs.
    """
    peptides = {
        "AAAAAAAAA": {"SB": {"HLA-A*01:01"}, "WB": set(), "NB": set()},
        "CCCCCCCCC": {"SB": {"HLA-A*02:01"}, "WB": set(), "NB": set()},
        "BBBBBBBBB": {"SB": {"HLA-A*03:01"}, "WB": set(), "NB": set()},
        "DDDDDDDDD": {"SB": {"HLA-A*11:01"}, "WB": set(), "NB": set()},
    }
    chosen = {"SB": set(peptides), "WB": set(), "NB": set()}

    frame = filtering.summary_frame(peptides, chosen)
    # Every peptide ties at one binding event, so order is decided purely by
    # the tie-break.
    assert list(frame["Peptide"]) == sorted(peptides)
    assert list(frame["Peptide"]) == list(
        filtering.summary_frame(peptides, chosen)["Peptide"])
