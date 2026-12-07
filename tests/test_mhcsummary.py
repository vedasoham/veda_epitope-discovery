"""The counts above an MHC results table.

The thing being pinned is not arithmetic, it is *honesty about the source*.
The old page showed four zeros whether a run had bound nothing or whether
the file could not be read, and telling those apart meant opening a
terminal.
"""

import json

import pytest

from veda.services import mhcsummary


def hits(*rows):
    return [{"protein_id": p, "peptide": q, "allele": a,
             "affinity": aff, "rank": rank, "level": lvl}
            for p, q, a, aff, rank, lvl in rows]


SAMPLE = hits(
    ("P1", "AAAAAAAAA", "HLA-A01:01", 12.5, 0.10, "SB"),
    ("P1", "AAAAAAAAA", "HLA-B07:02", 980.0, 3.40, ""),
    ("P1", "CCCCCCCCC", "HLA-A01:01", 140.0, 1.20, "WB"),
    ("P2", "DDDDDDDDD", "HLA-A01:01", 44.0, 0.40, "SB"),
    ("P2", "EEEEEEEEE", "HLA-B07:02", 300.0, 1.90, "WB"),
)


@pytest.fixture
def folder(tmp_path):
    d = tmp_path / "netmhcpan"
    d.mkdir()
    (d / "netmhc_results.json").write_text(json.dumps(SAMPLE))
    return d


# --- the cutoffs --------------------------------------------------------------

def test_class_one_and_class_two_do_not_share_a_cutoff():
    """Using class I's thresholds on class II silently demotes binders.

    SB is %rank <= 0.5 for class I and <= 1.0 for class II; WB is <= 2.0 and
    <= 5.0. A peptide at rank 0.8 is a strong binder in class II and a weak
    one in class I, and nothing about the number says which.
    """
    assert mhcsummary.cutoffs_for("netmhcpan") == {"strong": 0.5, "weak": 2.0}
    assert mhcsummary.cutoffs_for("netmhciipan") == {"strong": 1.0, "weak": 5.0}


def test_the_summary_reports_the_cutoffs_its_levels_came_from(folder):
    out = mhcsummary.summarise("netmhciipan", folder / "netmhc_results.json")
    assert out["cutoffs"] == {"strong": 1.0, "weak": 5.0}


# --- where the numbers came from ---------------------------------------------

def test_a_scan_of_the_results_counts_peptides_not_predictions(folder):
    """Four peptides, five predictions. The header says peptides.

    A peptide is a strong binder if it binds *any* allele strongly, so the
    peptide counts and the prediction counts are different numbers and both
    are reported: `n_sb` is peptides, `n_sb_events` is predictions.
    """
    out = mhcsummary.summarise("netmhcpan", folder / "netmhc_results.json")
    assert out["source"] == "scan"
    assert out["n_peptides"] == 4
    assert out["n_alleles"] == 2
    assert out["n_sb"] == 2 and out["n_wb"] == 2 and out["n_nb"] == 0
    assert out["n_sb_events"] == 2 and out["n_wb_events"] == 2


def test_a_peptide_counts_once_at_its_strongest_level(folder):
    """AAAAAAAAA is SB for one allele and a non-binder for another.

    It is one strong binder, not one strong binder and one non-binder, or
    the percentages add up to more than a hundred.
    """
    out = mhcsummary.summarise("netmhcpan", folder / "netmhc_results.json")
    assert out["n_sb"] + out["n_wb"] + out["n_nb"] == out["n_peptides"]
    assert round(out["pct_sb"] + out["pct_wb"] + out["pct_nb"]) == 100


def test_a_stats_file_is_preferred_to_a_scan_and_says_so(folder):
    (folder / "netmhc_stats.json").write_text(json.dumps({
        "n_peptides": 1815, "n_alleles": 67,
        "n_sb": 45, "n_wb": 113, "n_nb": 1657}))
    out = mhcsummary.summarise("netmhcpan", folder / "netmhc_results.json")
    assert out["source"] == "stats-file"
    assert out["n_peptides"] == 1815


def test_a_run_that_has_not_happened_says_none_rather_than_zero(tmp_path):
    out = mhcsummary.summarise("netmhcpan", tmp_path / "netmhc_results.json")
    assert out["source"] == "none"
    assert out["n_peptides"] == 0
    assert out["cutoffs"] == {"strong": 0.5, "weak": 2.0}


def test_an_unreadable_result_file_is_a_result_too(folder):
    """The step page has to render for a truncated file, not 500."""
    (folder / "netmhc_results.json").write_text("[{\"peptide\": tru")
    out = mhcsummary.summarise("netmhcpan", folder / "netmhc_results.json")
    assert out["source"] == "none"


# --- what the log adds --------------------------------------------------------

def test_the_batch_counts_come_out_of_the_log_when_they_are_not_in_the_stats(
        folder):
    """Runs from before `mhc_runner` wrote a stats file still show progress.

    Project folders written by the Streamlit app are the normal case, not a
    migration edge: the whole point of keeping the layout was that those
    folders open.
    """
    # The strings `mhc_runner` actually writes, not a paraphrase of them. A
    # test that invents its own log format passes while the parser reads
    # nothing out of a real log.
    (folder / "NetMHCpan.log").write_text(
        "Total batches: 15\n"
        "Allele chunks: 4 (Total alleles: 67)\n")
    out = mhcsummary.summarise("netmhcpan", folder / "netmhc_results.json",
                               log_file=folder / "NetMHCpan.log")
    assert out["n_batches"] == 15
    assert out["n_parts"] == 4


def test_the_elapsed_time_comes_from_the_status_file(folder):
    (folder / "status.txt").write_text("completed:182.5")
    out = mhcsummary.summarise("netmhcpan", folder / "netmhc_results.json",
                               status_file=folder / "status.txt")
    assert out["elapsed_seconds"] == pytest.approx(182.5)


def test_a_running_status_has_no_elapsed_time_to_report(folder):
    (folder / "status.txt").write_text("running:1234:3:15:4")
    out = mhcsummary.summarise("netmhcpan", folder / "netmhc_results.json",
                               status_file=folder / "status.txt")
    assert out["elapsed_seconds"] is None
