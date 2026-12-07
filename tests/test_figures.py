"""The numbers behind the ten publication figures.

These figures are downloaded and put into papers, which sets the standard:
a wrong number here is not a cosmetic bug, and the one that matters most is
guarded first. Everything below is invented data in the real file formats.
"""

import json

import pytest

from backend.services import figures


@pytest.fixture
def project(tmp_path):
    """An empty project directory, shaped like a real one."""
    root = tmp_path / "run"
    for sub in ("netmhcpan", "netmhciipan", "deeploc2", "inputs", "vaxign",
                "algpred/algpred", "toxinpred/toxinpred",
                "il2pred/il2pred", "ifnepitope/ifnepitope"):
        (root / sub).mkdir(parents=True)
    return root


def mhc(path, rows):
    path.write_text(json.dumps(rows))


def no_counts():
    return {"Input": "N/A", "MHC": "N/A", "Vaxign": "N/A",
            "Safety": "N/A", "Cytokine": "N/A"}


# --- the class I / class II threshold ---------------------------------------
# NetMHCpan calls a strong binder at %rank <= 0.5 and a weak one at <= 2.0.
# NetMHCIIpan uses 1.0 and 5.0. Applying the class I numbers to a class II
# file demotes every peptide between the two, and Figures 3 and 4 then
# disagree with the counts Step 3 reports -- in a figure that goes into a
# paper. These are the regression guard for that.

def test_class_two_thresholds_are_not_class_one_thresholds(project):
    """A rank of 0.8 is strong for class II and weak for class I."""
    mhc(project / "netmhciipan" / "netmhc_results.json",
        [{"peptide": "PEPTIDEAA", "allele": "DRB1_0101", "rank": 0.8}])
    bundle = figures.load(project, no_counts())
    counts = {r["Category"]: r["Count"] for r in bundle["fig3"]["records"]}
    assert counts["Strong Binders"] == 1
    assert counts["Weak Binders"] == 0


def test_the_same_rank_is_weak_for_class_one(project):
    mhc(project / "netmhcpan" / "netmhc_results.json",
        [{"peptide": "PEPTIDEAA", "allele": "HLA-A0201", "rank": 0.8}])
    bundle = figures.load(project, no_counts())
    counts = {r["Category"]: r["Count"] for r in bundle["fig3"]["records"]}
    assert counts["Strong Binders"] == 0
    assert counts["Weak Binders"] == 1


def test_class_two_weak_cutoff_reaches_five(project):
    """3.0 is a weak binder for class II and a non-binder for class I."""
    mhc(project / "netmhciipan" / "netmhc_results.json",
        [{"peptide": "PEPTIDEAA", "allele": "DRB1_0101", "rank": 3.0}])
    bundle = figures.load(project, no_counts())
    counts = {r["Category"]: r["Count"] for r in bundle["fig3"]["records"]}
    assert counts["Weak Binders"] == 1
    assert counts["Non Binders"] == 0


def test_an_explicit_level_beats_the_rank_arithmetic(project):
    """parsers writes `level` with the right cutoff; trust it when present."""
    mhc(project / "netmhcpan" / "netmhc_results.json",
        [{"peptide": "PEPTIDEAA", "allele": "HLA-A0201",
          "rank": 9.9, "level": "SB"}])
    bundle = figures.load(project, no_counts())
    counts = {r["Category"]: r["Count"] for r in bundle["fig3"]["records"]}
    assert counts["Strong Binders"] == 1


def test_a_nonsense_level_falls_back_to_the_rank(project):
    mhc(project / "netmhcpan" / "netmhc_results.json",
        [{"peptide": "PEPTIDEAA", "allele": "HLA-A0201",
          "rank": 0.1, "level": "????"}])
    bundle = figures.load(project, no_counts())
    counts = {r["Category"]: r["Count"] for r in bundle["fig3"]["records"]}
    assert counts["Strong Binders"] == 1


def test_an_unparseable_rank_is_a_non_binder_not_a_crash(project):
    mhc(project / "netmhcpan" / "netmhc_results.json",
        [{"peptide": "PEPTIDEAA", "allele": "HLA-A0201", "rank": "n/a"}])
    bundle = figures.load(project, no_counts())
    counts = {r["Category"]: r["Count"] for r in bundle["fig3"]["records"]}
    assert counts["Non Binders"] == 1


# --- counting peptides, not rows --------------------------------------------

def test_a_peptide_binding_many_alleles_counts_once(project):
    """Figure 3 is over unique peptides; a wide allele set must not inflate it."""
    mhc(project / "netmhcpan" / "netmhc_results.json",
        [{"peptide": "PEPTIDEAA", "allele": f"HLA-A{i}", "rank": 0.1}
         for i in range(5)])
    bundle = figures.load(project, no_counts())
    counts = {r["Category"]: r["Count"] for r in bundle["fig3"]["records"]}
    assert counts["Input Peptides"] == 1
    assert counts["Strong Binders"] == 1


def test_strong_wins_over_weak_for_the_same_peptide(project):
    """The three bars partition the peptide set, so they have to add up."""
    mhc(project / "netmhcpan" / "netmhc_results.json", [
        {"peptide": "PEPTIDEAA", "allele": "A1", "rank": 0.1},
        {"peptide": "PEPTIDEAA", "allele": "A2", "rank": 1.5},
        {"peptide": "PEPTIDEBB", "allele": "A1", "rank": 1.5},
        {"peptide": "PEPTIDECC", "allele": "A1", "rank": 50.0},
    ])
    bundle = figures.load(project, no_counts())
    c = {r["Category"]: r["Count"] for r in bundle["fig3"]["records"]}
    assert (c["Strong Binders"], c["Weak Binders"], c["Non Binders"]) == (1, 1, 1)
    assert c["Strong Binders"] + c["Weak Binders"] + c["Non Binders"] == c["Input Peptides"]


def test_both_classes_are_merged(project):
    mhc(project / "netmhcpan" / "netmhc_results.json",
        [{"peptide": "CLASSONE", "allele": "A1", "rank": 0.1}])
    mhc(project / "netmhciipan" / "netmhc_results.json",
        [{"peptide": "CLASSTWO", "allele": "DRB1", "rank": 0.1}])
    bundle = figures.load(project, no_counts())
    c = {r["Category"]: r["Count"] for r in bundle["fig3"]["records"]}
    assert c["Input Peptides"] == 2
    assert c["Strong Binders"] == 2


# --- figure 4 and the empty-allele crash ------------------------------------

def test_figure_four_counts_alleles_per_peptide(project):
    mhc(project / "netmhcpan" / "netmhc_results.json",
        [{"peptide": "PEPA", "allele": "A1", "rank": 0.1},
         {"peptide": "PEPA", "allele": "A2", "rank": 0.1},
         {"peptide": "PEPB", "allele": "A1", "rank": 0.1}])
    bundle = figures.load(project, no_counts())
    by_pep = {r["Peptide"]: r["Allele_Count"] for r in bundle["fig4"]["records"]}
    assert by_pep == {"PEPA": 2, "PEPB": 1}


def test_figure_four_is_sorted_ascending(project):
    mhc(project / "netmhcpan" / "netmhc_results.json",
        [{"peptide": "PEPA", "allele": "A1", "rank": 0.1},
         {"peptide": "PEPA", "allele": "A2", "rank": 0.1},
         {"peptide": "PEPB", "allele": "A1", "rank": 0.1}])
    bundle = figures.load(project, no_counts())
    counts = [r["Allele_Count"] for r in bundle["fig4"]["records"]]
    assert counts == sorted(counts)


def test_a_project_with_no_mhc_results_does_not_crash(project):
    """This used to raise KeyError: 'Strong Binders' and take the whole
    Publication Figures step down before it rendered anything."""
    bundle = figures.load(project, no_counts())
    assert bundle["fig4_alleles"] == ["No data"]
    assert bundle["fig4"]["has_data"] is False
    assert bundle["fig3"]["has_data"] is False


def test_top_alleles_are_the_three_most_productive(project):
    rows = []
    for allele, n in (("A1", 5), ("A2", 3), ("A3", 2), ("A4", 1)):
        rows += [{"peptide": f"P{allele}{i}", "allele": allele, "rank": 0.1}
                 for i in range(n)]
    mhc(project / "netmhcpan" / "netmhc_results.json", rows)
    bundle = figures.load(project, no_counts())
    assert bundle["fig4_alleles"] == ["A1", "A2", "A3"]


# --- has_data: "ran and found nothing" vs "never ran" ------------------------

def test_has_data_is_false_for_a_tool_that_never_ran(project):
    bundle = figures.load(project, no_counts())
    for slug in figures.FIGURE_SLUGS:
        assert bundle[slug]["has_data"] is False, slug


def test_has_data_is_true_for_a_tool_that_ran_and_found_nothing(project):
    """An AlgPred run where every peptide was an allergen is real data."""
    (project / "algpred" / "algpred" / "algpred_results.csv").write_text(
        "ID,Prediction\nSYNTH1,Allergen\nSYNTH2,Allergen\n")
    bundle = figures.load(project, no_counts())
    assert bundle["fig7"]["has_data"] is True
    counts = {r["Category"]: r["Count"] for r in bundle["fig7"]["records"]}
    assert counts["Non-Allergen"] == 0
    assert counts["Allergen"] == 2


def test_every_figure_is_present_even_when_nothing_has_run(project):
    bundle = figures.load(project, no_counts())
    for slug in figures.FIGURE_SLUGS:
        assert bundle[slug]["records"], f"{slug} has no placeholder row"


# --- the counts that chain between figures ----------------------------------

def test_figure_ten_falls_back_to_zero_not_to_a_plausible_number(project):
    """This bar is downloaded as a publication figure. A placeholder that
    looks like a real count is indistinguishable once the PNG leaves."""
    bundle = figures.load(project, no_counts())
    counts = {r["Category"]: r["Count"] for r in bundle["fig10"]["records"]}
    assert counts["Filtered Input Peptides"] == 0


def test_figure_ten_uses_the_input_count_it_was_given(project):
    counts_in = no_counts()
    counts_in["Input"] = 1234
    bundle = figures.load(project, counts_in)
    counts = {r["Category"]: r["Count"] for r in bundle["fig10"]["records"]}
    assert counts["Filtered Input Peptides"] == 1234


def test_toxicity_input_bar_chains_from_allergenicity(project):
    """Figure 8's input is Figure 7's output when ToxinPred has not run."""
    (project / "algpred" / "algpred" / "algpred_results.csv").write_text(
        "ID,Prediction\nS1,Non-Allergen\nS2,Non-Allergen\nS3,Allergen\n")
    bundle = figures.load(project, no_counts())
    f8 = {r["Category"]: r["Count"] for r in bundle["fig8"]["records"]}
    assert f8["Input (Non-Allergens)"] == 2


# --- figures 1 and 2 ---------------------------------------------------------

def test_figure_one_counts_the_filtered_fasta(project):
    (project / "peptide.fasta").write_text(
        ">SYNTH1\nMKTAYIAKQR\n>SYNTH2\nQLVEAGGGLV\n")
    bundle = figures.load(project, no_counts())
    counts = {r["Category"]: r["Count"] for r in bundle["fig1"]["records"]}
    assert counts["Validated & Filtered Peptides"] == 2
    assert bundle["fig1"]["has_data"] is True


def test_figure_two_is_a_length_histogram(project):
    (project / "peptide.fasta").write_text(
        ">A\nMKTAYIAKQR\n>B\nQLVEAGGGLV\n>C\nMKTAY\n")
    bundle = figures.load(project, no_counts())
    hist = {r["Category"]: r["Count"] for r in bundle["fig2"]["records"]}
    assert hist == {5: 1, 10: 2}


# --- figure 5 ---------------------------------------------------------------

def test_requested_localization_bars_survive_a_zero(project):
    """Their absence is itself a result, so the bar stays at zero."""
    (project / "deeploc2" / "results.csv").write_text(
        "Protein_ID,Localizations\nSYNTH1,Cytoplasm\n")
    bundle = figures.load(project, no_counts())
    shown = {r["Category"] for r in bundle["fig5"]["records"]}
    assert "Cell membrane" in shown
    assert "Nucleus" not in shown, "a zero bar nobody asked for"


def test_figure_five_is_sorted_by_count(project):
    (project / "deeploc2" / "results.csv").write_text(
        "Protein_ID,Localizations\n"
        "S1,Cytoplasm\nS2,Cytoplasm\nS3,Nucleus\n")
    bundle = figures.load(project, no_counts())
    counts = [r["Count"] for r in bundle["fig5"]["records"]]
    assert counts == sorted(counts, reverse=True)


# --- finding files whose names are not fixed --------------------------------

def test_the_fragpipe_workbook_is_found_whatever_it_is_called(project):
    (project / "anything_at_all.xlsx").write_bytes(b"not really a workbook")
    assert figures.find_fragpipe_xlsx(project).name == "anything_at_all.xlsx"


def test_excel_lock_files_are_ignored(project):
    """Excel leaves ~$name.xlsx beside an open workbook; it is not the data."""
    (project / "~$real.xlsx").write_bytes(b"lock")
    (project / "real.xlsx").write_bytes(b"data")
    assert figures.find_fragpipe_xlsx(project).name == "real.xlsx"


def test_vaxign_output_is_found_under_its_input_name(project):
    """vaxign_worker writes <input_stem>.result.tsv, never vaxign.result.tsv."""
    (project / "vaxign" / "my_proteins.result.tsv").write_text("sample\tprediction\n")
    assert figures.find_vaxign_result(project).name == "my_proteins.result.tsv"


def test_no_vaxign_output_is_none_not_a_guess(project):
    assert figures.find_vaxign_result(project) is None


# --- the signature, which is what makes caching safe ------------------------

def test_the_signature_moves_when_a_result_file_changes(project):
    target = project / "netmhcpan" / "netmhc_results.json"
    mhc(target, [{"peptide": "P1", "allele": "A1", "rank": 0.1}])
    first = figures.signature(project)
    mhc(target, [{"peptide": "P1", "allele": "A1", "rank": 0.1},
                 {"peptide": "P2", "allele": "A1", "rank": 0.1}])
    assert figures.signature(project) != first


def test_two_projects_never_share_a_signature(tmp_path):
    """Identical files in two runs must not serve each other's numbers."""
    sigs = []
    for name in ("run_a", "run_b"):
        root = tmp_path / name
        (root / "netmhcpan").mkdir(parents=True)
        mhc(root / "netmhcpan" / "netmhc_results.json",
            [{"peptide": "P1", "allele": "A1", "rank": 0.1}])
        sigs.append(figures.signature(root))
    assert sigs[0] != sigs[1]


def test_cached_load_notices_new_results(project):
    target = project / "netmhcpan" / "netmhc_results.json"
    mhc(target, [{"peptide": "P1", "allele": "A1", "rank": 0.1}])
    first = figures.cached_load(project, no_counts())
    assert first["fig3"]["records"][0]["Count"] == 1

    mhc(target, [{"peptide": "P1", "allele": "A1", "rank": 0.1},
                 {"peptide": "P2", "allele": "A1", "rank": 0.1}])
    again = figures.cached_load(project, no_counts())
    assert again["fig3"]["records"][0]["Count"] == 2


# --- the shim the Streamlit figures still use -------------------------------

def test_as_frames_gives_every_figure_a_frame(project):
    bundle = figures.load(project, no_counts())
    frames = figures.as_frames(bundle)
    for slug in figures.FIGURE_SLUGS:
        assert not frames[slug].empty, slug
    assert frames["fig4_alleles"] == ["No data"]


def test_as_frames_keeps_the_columns_the_plot_code_asks_for(project):
    bundle = figures.load(project, no_counts())
    frames = figures.as_frames(bundle)
    assert list(frames["fig1"].columns) == ["Category", "Count"]
    assert list(frames["fig4"].columns) == ["Peptide", "Allele_Count"]
    assert set(frames["fig6"].columns) == {"Peptide", "prediction",
                                           "Antigenic_Score"}


# --- StateManager ------------------------------------------------------------

def test_counts_are_na_when_nothing_has_run(project):
    counts = figures.StateManager(project).get_pipeline_counts()
    assert counts["MHC"] == "N/A"


def test_na_and_zero_mean_different_things(project):
    """"Not run" and "ran, nothing survived" must not look the same."""
    (project / "inputs" / "SB_peptides.fasta").write_text("")
    counts = figures.StateManager(project).get_pipeline_counts()
    assert counts["MHC"] == 0
    assert counts["Vaxign"] == "N/A"


def test_metadata_is_preferred_over_recounting(project):
    (project / "project_data.json").write_text(json.dumps(
        {"upload_and_filter": {"outputs": {"n_peptides": 77}}}))
    counts = figures.StateManager(project).get_pipeline_counts()
    assert counts["Input"] == 77


def test_corrupt_metadata_is_not_fatal(project):
    (project / "project_data.json").write_text("{not json")
    assert figures.StateManager(project).metadata == {}


def test_cytokine_inducers_are_counted_once_across_both_tools(project):
    (project / "il2pred" / "il2pred" / "il2pred_results.csv").write_text(
        "ID,Prediction\nSYNTH1,il2 inducing\n")
    (project / "ifnepitope" / "ifnepitope" / "ifnepitope_results.csv").write_text(
        "ID,Prediction\nSYNTH1,IFN-γ inducer\n")
    counts = figures.StateManager(project).get_pipeline_counts()
    assert counts["Cytokine"] == 1


def test_master_table_is_empty_without_results(project):
    assert figures.StateManager(project).get_real_master_df().empty


def test_master_table_keeps_the_best_rank_per_peptide(project):
    mhc(project / "netmhcpan" / "netmhc_results.json",
        [{"peptide": "PEPA", "allele": "A1", "rank": 2.0},
         {"peptide": "PEPA", "allele": "A2", "rank": 0.3}])
    df = figures.StateManager(project).get_real_master_df()
    assert len(df) == 1
    assert df.iloc[0]["Binding_Rank"] == 0.3
    assert df.iloc[0]["Target_Allele"] == "A2"


def test_master_table_sorts_safe_peptides_first(project):
    mhc(project / "netmhcpan" / "netmhc_results.json",
        [{"peptide": "SAFEPEP", "allele": "A1", "rank": 1.0},
         {"peptide": "TOXICPEP", "allele": "A1", "rank": 0.1}])
    (project / "toxinpred" / "toxinpred" / "toxinpred_results.csv").write_text(
        "ID,Prediction\nSAFEPEP,Non-Toxin\nTOXICPEP,Toxin\n")
    df = figures.StateManager(project).get_real_master_df()
    assert list(df["Peptide"]) == ["SAFEPEP", "TOXICPEP"], \
        "a toxic peptide outranked a safe one on binding alone"
