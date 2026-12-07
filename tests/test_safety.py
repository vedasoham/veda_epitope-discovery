"""The safety intersection: AlgPred and ToxinPred, read and combined.

Everything here is invented data in the real file formats -- the column
names are the ones the two tools actually write, which is the detail the
code is most likely to get wrong: AlgPred 2.0 calls the id column `Subject`
and ToxinPred 2.0 calls it `ID`.
"""

import csv

import pytest

from veda.services import safety


def write_csv(path, header, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def write_fasta(path, records, width=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for header, sequence in records:
        lines.append(f">{header}")
        if width:
            lines += [sequence[i:i + width]
                      for i in range(0, len(sequence), width)]
        else:
            lines.append(sequence)
    path.write_text("\n".join(lines) + "\n")


def algpred(root, rows):
    write_csv(root / "algpred/algpred/algpred_results.csv",
              ["Subject", "ML Score", "MERCI Score", "BLAST Score",
               "Hybrid Score", "Prediction"],
              [[pid, 0.4, 0, 0, 0.4, verdict] for pid, verdict in rows])


def toxinpred(root, rows):
    write_csv(root / "toxinpred/toxinpred/toxinpred_results.csv",
              ["ID", "Sequence", "ML_Score", "Prediction"],
              [[pid, "", 0.6, verdict] for pid, verdict in rows])


@pytest.fixture
def project(tmp_path):
    """Three peptides from two proteins: one safe, one allergen, one toxin."""
    root = tmp_path / "run"
    root.mkdir()
    write_fasta(root / "inputs/vaxign_sb_peptides.fasta",
                [("p1", "ACDEFGHIKL"), ("p2", "MNPQRSTVWY"),
                 ("p3", "GGGGGCCCCC")])
    write_fasta(root / "inputs/SB_proteins.fasta",
                [("prot1", "XXXACDEFGHIKLXXX"), ("prot2", "YYYMNPQRSTVWYYYY")])
    algpred(root, [("p1", "Non-Allergen"), ("p2", "Non-Allergen"),
                   ("p3", "Allergen")])
    toxinpred(root, [("p1", "Non-Toxin"), ("p2", "Toxin"),
                     ("p3", "Non-Toxin")])
    return root


# --- reading, without writing -------------------------------------------------

def test_the_card_counts_both_tools_and_their_overlap(project):
    found = safety.summary(project)
    assert found["algpred"]["total"] == 3
    assert found["algpred"]["safe"] == 2
    assert found["toxinpred"]["safe"] == 2
    assert found["both"] == 1                 # only p1 passed both
    assert found["ready"] is True
    assert found["peptide_source"] == "inputs/vaxign_sb_peptides.fasta"
    assert found["protein_source"] == "inputs/SB_proteins.fasta"
    assert found["existing"] is None


def test_a_tool_that_cleared_nothing_is_not_a_tool_that_did_not_run(project):
    """The distinction this lab's own data turns on: a real project here has
    five peptides, three non-toxic and none non-allergenic. Its intersection
    is empty because AlgPred ran and rejected everything."""
    algpred(project, [("p1", "Allergen"), ("p2", "Allergen"),
                      ("p3", "Allergen")])
    found = safety.summary(project)
    assert found["algpred"]["present"] is True
    assert found["algpred"]["safe"] == 0
    assert found["both"] == 0
    assert found["ready"] is True


def test_a_tool_that_has_not_run_is_reported_as_absent(project):
    (project / "algpred/algpred/algpred_results.csv").unlink()
    found = safety.summary(project)
    assert found["algpred"]["present"] is False
    assert found["ready"] is False
    assert found["both"] == 0


def test_the_id_column_is_found_under_either_name(project):
    """AlgPred writes `Subject`, ToxinPred writes `ID`, and each is looked
    up under the other's name as a fallback."""
    write_csv(project / "algpred/algpred/algpred_results.csv",
              ["ID", "Prediction"],
              [["p1", "Non-Allergen"], ["p2", "Non-Allergen"],
               ["p3", "Allergen"]])
    assert safety.summary(project)["both"] == 1


def test_counting_what_is_already_on_disk(project):
    safety.build(project)
    existing = safety.summary(project)["existing"]
    assert existing["path"] == "inputs/safe_peptides.fasta"
    assert existing["n_peptides"] == 1


# --- writing ------------------------------------------------------------------

def test_the_safe_peptides_are_the_intersection_in_sorted_order(project):
    algpred(project, [("p3", "Non-Allergen"), ("p1", "Non-Allergen"),
                      ("p2", "Non-Allergen")])
    toxinpred(project, [("p3", "Non-Toxin"), ("p1", "Non-Toxin"),
                        ("p2", "Non-Toxin")])
    result = safety.build(project)
    assert result["peptides"]["n"] == 3
    written = (project / "inputs/safe_peptides.fasta").read_text()
    assert written == (">p1\nACDEFGHIKL\n>p2\nMNPQRSTVWY\n"
                       ">p3\nGGGGGCCCCC\n")


def test_the_proteins_kept_are_the_ones_containing_a_safe_peptide(project):
    result = safety.build(project)
    assert result["proteins"]["n"] == 1
    assert (project / "inputs/safe_proteins.fasta").read_text() == (
        ">prot1\nXXXACDEFGHIKLXXX\n")


def test_an_id_with_no_sequence_anywhere_is_named_not_dropped(project):
    """An id in both result files that no FASTA has means the results and
    the FASTA are from different runs."""
    algpred(project, [("p1", "Non-Allergen"), ("ghost", "Non-Allergen")])
    toxinpred(project, [("p1", "Non-Toxin"), ("ghost", "Non-Toxin")])
    result = safety.build(project)
    assert result["unresolved"] == ["ghost"]
    assert result["peptides"]["n"] == 1


def test_a_wrapped_peptide_fasta_is_read_whole(project):
    """Deliberately not Streamlit's behaviour. Its inline reader kept only
    the first line of each record, so a FASTA wrapped at 6 columns gave it
    6-amino-acid peptides. Measured against the old code: 60 aa kept of
    105. See the module docstring in services/safety.py."""
    write_fasta(project / "inputs/vaxign_sb_peptides.fasta",
                [("p1", "ACDEFGHIKL")], width=6)
    safety.build(project)
    assert (project / "inputs/safe_peptides.fasta").read_text() == (
        ">p1\nACDEFGHIKL\n")


# --- the three refusals, which are three different things to do next ----------

def test_no_results_yet_says_which_steps_to_run(project):
    (project / "algpred/algpred/algpred_results.csv").unlink()
    (project / "toxinpred/toxinpred/toxinpred_results.csv").unlink()
    with pytest.raises(ValueError) as caught:
        safety.build(project)
    assert "AlgPred and ToxinPred have no results" in str(caught.value)
    assert "step 8 and step 9" in str(caught.value)


def test_an_empty_intersection_reports_both_tools_numbers(project):
    algpred(project, [("p1", "Allergen"), ("p2", "Allergen"),
                      ("p3", "Allergen")])
    with pytest.raises(ValueError) as caught:
        safety.build(project)
    message = str(caught.value)
    assert "AlgPred cleared 0 of 3" in message
    assert "ToxinPred 2 of 3" in message


def test_no_peptide_fasta_at_all_lists_the_names_it_looked_for(project):
    (project / "inputs/vaxign_sb_peptides.fasta").unlink()
    with pytest.raises(ValueError) as caught:
        safety.build(project)
    assert "inputs/vaxign_peptides.fasta" in str(caught.value)


def test_nothing_is_written_when_the_build_is_refused(project):
    algpred(project, [("p1", "Allergen")])
    with pytest.raises(ValueError):
        safety.build(project)
    assert not (project / "inputs/safe_peptides.fasta").exists()
