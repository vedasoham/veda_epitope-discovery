"""The numbers behind the ten publication figures.

These figures are downloaded and put into papers, which sets the standard:
a wrong number here is not a cosmetic bug, and the one that matters most is
guarded first. Everything below is invented data in the real file formats.
"""

import json

import pytest

from veda.services import figures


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


def test_figure_one_counts_a_fasta_upload_too(project):
    """A FASTA project has no workbook to count, and used to report 0.

    `total_uploaded` came only from a FragPipe `.xlsx`, so every project
    started from a protein FASTA drew "Total Uploaded Peptides: 0" beside
    a non-zero "Validated & Filtered" bar -- in a figure that goes into a
    paper, saying the 25 sequences downstream came from nothing. In FASTA
    mode `peptide.fasta` is a byte copy of the upload, so the honest answer
    is the two bars being equal: nothing was dropped.
    """
    (project / "peptide.fasta").write_text(
        ">SYNTH1\nMKTAYIAKQR\n>SYNTH2\nQLVEAGGGLV\n")
    (project / "project_data.json").write_text(json.dumps({
        "upload_and_filter": {"inputs": {"filename": "proteome.fasta"},
                              "outputs": {"n_sequences": 2},
                              "parameters": {"type": "fasta"}}}))
    bundle = figures.load(project, no_counts())
    counts = {r["Category"]: r["Count"] for r in bundle["fig1"]["records"]}
    assert counts["Total Uploaded Peptides"] == 2


def test_figure_one_still_prefers_the_workbook_it_can_see(project):
    """A FragPipe project counts rows in the workbook, as it always did.

    The recorded `n_sequences` is a FASTA-mode number; a FragPipe run
    records `n_peptides` after filtering, which is the *other* bar.
    """
    (project / "peptide.fasta").write_text(">A\nMKTAYIAKQR\n")
    (project / "project_data.json").write_text(json.dumps({
        "upload_and_filter": {"outputs": {"n_peptides": 1},
                              "parameters": {"type": "fragpipe"}}}))
    bundle = figures.load(project, no_counts())
    counts = {r["Category"]: r["Count"] for r in bundle["fig1"]["records"]}
    assert counts["Total Uploaded Peptides"] == 0, (
        "no workbook on disk, and a FragPipe run must not borrow the "
        "FASTA-mode count")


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
    assert figures.find_fragpipe_export(project).name == "anything_at_all.xlsx"


def test_excel_lock_files_are_ignored(project):
    """Excel leaves ~$name.xlsx beside an open workbook; it is not the data."""
    (project / "~$real.xlsx").write_bytes(b"lock")
    (project / "real.xlsx").write_bytes(b"data")
    assert figures.find_fragpipe_export(project).name == "real.xlsx"


def test_a_workbook_is_preferred_over_a_text_export(project):
    """Both can be present -- step 1 copies the upload in beside the rest.
    The workbook is the richer file and the order in EXPORT_SUFFIXES says
    so, so the choice is not left to whichever name sorts first."""
    (project / "a_export.tsv").write_text("Peptide Sequence\nAAAA\n")
    (project / "z_export.xlsx").write_bytes(b"data")
    assert figures.find_fragpipe_export(project).name == "z_export.xlsx"


def test_an_unreadable_export_is_no_count_rather_than_a_wrong_one(project):
    """`write_bytes(b"not really a workbook")` is what the test above
    leaves on disk, and pandas cannot open it. Figure 1 must not then
    publish a confident 0 -- it falls back to what the run recorded."""
    (project / "broken.xlsx").write_bytes(b"not really a workbook")
    assert figures.count_export_rows(project / "broken.xlsx") is None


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


# --- figure 6: the score, not the class call ---------------------------------

def vaxign(project, rows):
    """Vaxign-ML's result TSV, named after its input as the tool names it."""
    (project / "vaxign" / "SB_proteins.result.tsv").write_text(
        "sample\tprediction\tprotegenicity\n"
        + "".join(f"{s}\t{p:f}\t{g:f}\n" for s, p, g in rows))


def test_figure_six_plots_the_score_rather_than_the_class_call(project):
    """`prediction` is 0 or 1. `protegenicity` is what ranked the proteins.

    The figure was built from `prediction` under the title "Antigenic
    Score", so a chart that claimed to rank candidates was twenty-five
    bars of zero with two of one -- while the real score sat in the next
    column of the same file.
    """
    vaxign(project, [("sp|SYN0001|OMPA_SYNTH", 0.0, 90.909091),
                     ("sp|SYN0016|RPOB_SYNTH", 1.0, 97.5)])
    bundle = figures.load(project, no_counts())
    scores = {r["Peptide"]: r["Antigenic_Score"]
              for r in bundle["fig6"]["records"]}
    assert round(scores["sp|SYN0001|OMPA_SYNTH"], 3) == 90.909
    assert round(scores["sp|SYN0016|RPOB_SYNTH"], 3) == 97.5


def test_figure_six_keeps_the_class_call_beside_the_score(project):
    """The Protective antigens panel counts `prediction`, and the two
    numbers have to agree about the same protein."""
    vaxign(project, [("sp|SYN0001|OMPA_SYNTH", 0.0, 90.909091),
                     ("sp|SYN0016|RPOB_SYNTH", 1.0, 97.5)])
    bundle = figures.load(project, no_counts())
    calls = {r["Peptide"]: r["prediction"]
             for r in bundle["fig6"]["records"]}
    assert calls == {"sp|SYN0001|OMPA_SYNTH": 0.0,
                     "sp|SYN0016|RPOB_SYNTH": 1.0}


def test_figure_six_falls_back_to_the_call_for_a_result_without_the_score(
        project):
    """An older Vaxign-ML wrote no `protegenicity` column. Drawing nothing
    is worse than drawing what is there."""
    (project / "vaxign" / "SB_proteins.result.tsv").write_text(
        "sample\tprediction\nsp|SYN0016|RPOB_SYNTH\t1.000000\n")
    bundle = figures.load(project, no_counts())
    record = bundle["fig6"]["records"][0]
    assert record["Antigenic_Score"] == 1.0
    assert bundle["fig6"]["has_data"] is True


def test_figure_six_is_labelled_for_proteins_and_for_the_score():
    """Vaxign-ML is handed `inputs/SB_proteins.fasta`. Every label on this
    figure said "Peptide"."""
    from veda import figurespec
    spec = next(s for s in figurespec.ALL if s.slug == "fig6")
    assert spec.title == "Protegenicity Score by Protein"
    assert spec.y_title == "Protein"
    assert "Protegenicity" in spec.x_title


# --- the identifier column each tool actually writes --------------------------
# Every reader here guessed the id column from the pair ("ID", "Subject").
# The five tools write five different headers, and two of them are in
# neither name:
#
#     AlgPred      Subject
#     ToxinPred    ID
#     IL2Pred      Subject
#     IL4Pred      Sequence_ID   -- and the value keeps the FASTA ">"
#     IFNEpitope   Seq_ID
#
# `row.get("ID", row.get("Subject", ""))` therefore returns "" for every
# IFNEpitope and IL4Pred row. It does not raise, it does not log: the
# identifier is empty, the join misses, and the figure is drawn from the
# rows that happened to match. That is why these are asserted on the
# numbers a figure reports, not on the helper.

def cytokine_project(root, **files):
    for sub in ("il4pred/il4pred",):
        (root / sub).mkdir(parents=True, exist_ok=True)
    for rel, text in files.items():
        (root / rel).write_text(text)


IFN_CSV = (
    "Seq_ID,Sequence,ML_Score,BLAST_Score,Total_Score,Prediction\n"
    "pep1,ACDEFGHIK,0.9,0,0.9,IFN-γ inducer\n"
    "pep2,KLMNPQRST,0.8,0,0.8,IFN-γ inducer\n"
    "pep3,WYACDEFGH,0.1,0,0.1,Non-inducer\n"
)
IL4_CSV = (
    "Sequence_ID,Sequence,Score,Prediction\n"
    ">pep1,ACDEFGHIK,0.9,IL4-inducing\n"
    ">pep4,MNPQRSTVW,0.7,IL4-inducing\n"
    ">pep3,WYACDEFGH,0.1,IL4 non-inducing\n"
)
IL2_CSV = (
    "Subject,Sequence,ML Score,Prediction,PPV\n"
    "pep1,ACDEFGHIK,0.9,il2 inducing,0.9\n"
    "pep5,STVWYACDE,0.8,il2 inducing,0.8\n"
)


def test_every_ifn_inducer_is_counted_not_collapsed_into_one(project):
    """Two inducers, two identifiers -- not one empty string twice.

    `Seq_ID` is in neither name the reader looked for, so every row of
    this file returned the same "" and the set of inducing peptides had
    exactly one member however many there were.
    """
    cytokine_project(project,
                     **{"ifnepitope/ifnepitope/ifnepitope_results.csv": IFN_CSV})
    counts = figures.StateManager(project).get_pipeline_counts()
    assert counts["Cytokine"] == 2


def test_il4pred_reaches_the_cytokine_count_at_all(project):
    """Step 11 runs, writes its file, and was read by nothing.

    Its result was listed among the files that expire the figure cache --
    so a change to it redrew figures that had never read it.
    """
    cytokine_project(project,
                     **{"il4pred/il4pred/il4pred_results.csv": IL4_CSV})
    counts = figures.StateManager(project).get_pipeline_counts()
    assert counts["Cytokine"] == 2


def test_a_peptide_induced_by_two_cytokines_is_still_one_peptide(project):
    """pep1 is called an inducer by all three; pep3 by none."""
    cytokine_project(project, **{
        "ifnepitope/ifnepitope/ifnepitope_results.csv": IFN_CSV,
        "il4pred/il4pred/il4pred_results.csv": IL4_CSV,
        "il2pred/il2pred/il2pred_results.csv": IL2_CSV,
    })
    counts = figures.StateManager(project).get_pipeline_counts()
    # pep1, pep2 (IFN), pep4 (IL-4), pep5 (IL-2). pep3 induces nothing.
    assert counts["Cytokine"] == 4


def test_the_il4_leading_angle_bracket_is_not_part_of_the_identifier(project):
    """IL4Pred echoes the FASTA header verbatim, ">" and all.

    Left on, ">pep1" and "pep1" are two different peptides and the same
    peptide is counted twice the moment a second tool names it.
    """
    cytokine_project(project, **{
        "il4pred/il4pred/il4pred_results.csv": IL4_CSV,
        "ifnepitope/ifnepitope/ifnepitope_results.csv": IFN_CSV,
    })
    counts = figures.StateManager(project).get_pipeline_counts()
    # pep1 is in both files. Four distinct peptides induce something.
    assert counts["Cytokine"] == 3


def test_figure_nine_has_a_bar_for_il4(project):
    """Three cytokine steps run, three bars. IL-4 had none."""
    cytokine_project(project, **{
        "il4pred/il4pred/il4pred_results.csv": IL4_CSV,
    })
    (project / "inputs" / "safe_peptides.fasta").write_text(
        ">pep1\nACDEFGHIK\n>pep3\nWYACDEFGH\n>pep4\nMNPQRSTVW\n")
    rows = figures.load(project, no_counts())["fig9"]["records"]
    bars = {r["Category"]: r["Count"] for r in rows}
    assert bars["IL-4 Inducers"] == 2


def test_figure_ten_counts_il4_in_the_attrition(project):
    cytokine_project(project, **{
        "il4pred/il4pred/il4pred_results.csv": IL4_CSV,
    })
    rows = figures.load(project, no_counts())["fig10"]["records"]
    bars = {r["Category"]: r["Count"] for r in rows}
    assert bars["IL-4 Inducers"] == 2


# --- the file the Vaxign stage actually writes --------------------------------

def test_the_vaxign_stage_counts_the_file_something_writes(project):
    """`inputs/vaxign_peptides.fasta` is written by nothing in either tree.

    `services/vaxign.py` writes `inputs/vaxign_sb_peptides.fasta`. Reading
    the other name means the Vaxign stage reports "N/A" on every project
    that has in fact run it, and `Protegenicity` in the master table is
    0.0 for every peptide ever scored.
    """
    (project / "inputs" / "vaxign_sb_peptides.fasta").write_text(
        ">p1\nACDEFGHIK\n>p2\nKLMNPQRST\n")
    counts = figures.StateManager(project).get_pipeline_counts()
    assert counts["Vaxign"] == 2


# --- IFNEpitope's two output shapes -------------------------------------------
# Predict mode writes one row per sequence. Scan mode slides a window and
# writes one row per WINDOW, with an extra Pattern_ID column and Seq_ID
# repeating down the file:
#
#     Seq_ID,Pattern_ID,Sequence,ML_Score,BLAST_Score,Total_Score,Prediction
#     pep1,Pattern_1,ACDEFGHIK,0.54,0,0.54,IFN-γ inducer
#     pep1,Pattern_2,CDEFGHIKL,0.63,0,0.63,IFN-γ inducer
#
# Counting rows then counts windows. Six peptides scanned at width 9 give
# 23 rows, so Figure 9 drew an "IFN-γ Inducers" bar of 23 beside an
# "Input (Non-Toxic Peptides)" bar of 6 -- a subset four times the size of
# the set it came from. Counting distinct identifiers is the same number
# in predict mode and the right one in scan mode.

IFN_SCAN_CSV = (
    "Seq_ID,Pattern_ID,Sequence,ML_Score,BLAST_Score,Total_Score,Prediction\n"
    "pep1,Pattern_1,ACDEFGHIK,0.54,0,0.54,IFN-γ inducer\n"
    "pep1,Pattern_2,CDEFGHIKL,0.63,0,0.63,IFN-γ inducer\n"
    "pep1,Pattern_3,DEFGHIKLM,0.61,0,0.61,IFN-γ inducer\n"
    "pep2,Pattern_1,KKLVFFAED,0.60,0,0.60,IFN-γ inducer\n"
    "pep2,Pattern_2,KLVFFAEDV,0.20,0,0.20,Non-inducer\n"
    "pep3,Pattern_1,WYACDEFGH,0.10,0,0.10,Non-inducer\n"
)


def test_a_scanned_protein_is_one_inducer_not_one_per_window(project):
    """Two of the three sequences have an inducing window. Not four."""
    cytokine_project(project, **{
        "ifnepitope/ifnepitope/ifnepitope_results.csv": IFN_SCAN_CSV})
    rows = figures.load(project, no_counts())["fig9"]["records"]
    bars = {r["Category"]: r["Count"] for r in rows}
    assert bars["IFN-γ Inducers"] == 2


def test_the_scan_bar_cannot_exceed_the_set_it_came_from(project):
    """The property that made the old number obviously wrong on sight."""
    cytokine_project(project, **{
        "ifnepitope/ifnepitope/ifnepitope_results.csv": IFN_SCAN_CSV})
    (project / "inputs" / "safe_peptides.fasta").write_text(
        ">pep1\nACDEFGHIKLM\n>pep2\nKKLVFFAEDVG\n>pep3\nWYACDEFGH\n")
    bars = {r["Category"]: r["Count"]
            for r in figures.load(project, no_counts())["fig9"]["records"]}
    assert bars["IFN-γ Inducers"] <= bars["Input (Non-Toxic Peptides)"]


def test_predict_mode_counts_are_unchanged_by_the_deduplication(project):
    """One row per sequence already, so distinct ids and rows agree."""
    cytokine_project(project, **{
        "ifnepitope/ifnepitope/ifnepitope_results.csv": IFN_CSV})
    bars = {r["Category"]: r["Count"]
            for r in figures.load(project, no_counts())["fig9"]["records"]}
    assert bars["IFN-γ Inducers"] == 2


# --- what step 1 was actually handed ------------------------------------------
# Figure 1 is "uploaded vs validated". The uploaded half was read only from
# `*.xlsx`, but step 1 accepts a FragPipe export as .tsv, .xlsx OR .csv
# (UPLOAD_SUFFIXES in services/step1.py). A project started from a .tsv --
# which is what FragPipe writes by default -- therefore published a figure
# reading "Total Uploaded Peptides: 0" beside a non-zero validated bar: the
# peptides downstream came from nowhere.

FRAGPIPE_TSV = (
    "Peptide Sequence\tProtein ID\tProtein Description\n"
    "AAAAAEQQQFYL\tF1MPE5\tImportin 5\n"
    "ACDEFGHIKLMN\tP12345\tSomething else\n"
    "KKLVFFAEDVGS\tQ67890\tA third one\n"
)


def test_a_fragpipe_tsv_export_is_counted_like_a_workbook(project):
    (project / "peptides.tsv").write_text(FRAGPIPE_TSV)
    (project / "peptide.fasta").write_text(">p1\nAAAAAEQQQFYL\n>p2\nACDEFGHIKLMN\n")
    bars = {r["Category"]: r["Count"]
            for r in figures.load(project, no_counts())["fig1"]["records"]}
    assert bars["Total Uploaded Peptides"] == 3
    assert bars["Validated & Filtered Peptides"] == 2


def test_a_csv_export_is_counted_too(project):
    (project / "peptides.csv").write_text(
        FRAGPIPE_TSV.replace("\t", ","))
    (project / "peptide.fasta").write_text(">p1\nAAAAAEQQQFYL\n")
    bars = {r["Category"]: r["Count"]
            for r in figures.load(project, no_counts())["fig1"]["records"]}
    assert bars["Total Uploaded Peptides"] == 3


def test_validated_never_exceeds_uploaded_when_the_export_is_there(project):
    """The property that made the published figure obviously wrong."""
    (project / "peptides.tsv").write_text(FRAGPIPE_TSV)
    (project / "peptide.fasta").write_text(
        ">p1\nAAAAAEQQQFYL\n>p2\nACDEFGHIKLMN\n>p3\nKKLVFFAEDVGS\n")
    bars = {r["Category"]: r["Count"]
            for r in figures.load(project, no_counts())["fig1"]["records"]}
    assert bars["Total Uploaded Peptides"] >= bars["Validated & Filtered Peptides"]


# --- a denominator the numerators came from -----------------------------------
# Figure 9's input bar was the safe-peptide set, falling back to ToxinPred's
# non-toxic count when that set had never been built. But the cytokine tools
# are run on whatever the user chose, which need not be either: on a real
# project the bar read 5 beside IL-2 Inducers 26 and IFN-γ Inducers 10 --
# three subsets of a set of five, two of them larger than it.

def test_the_cytokine_input_bar_is_what_the_tools_actually_scored(project):
    """No safe-peptide set: the denominator is the file's own row count."""
    cytokine_project(project, **{
        "il2pred/il2pred/il2pred_results.csv": IL2_CSV,
        "ifnepitope/ifnepitope/ifnepitope_results.csv": IFN_CSV,
    })
    (project / "toxinpred/toxinpred").mkdir(parents=True, exist_ok=True)
    (project / "toxinpred/toxinpred/toxinpred_results.csv").write_text(
        "ID,Prediction\npep1,Non-Toxin\npep2,Toxin\n")
    bars = {r["Category"]: r["Count"]
            for r in figures.load(project, no_counts())["fig9"]["records"]}
    for name in ("IL-2 Inducers", "IL-4 Inducers", "IFN-γ Inducers"):
        assert bars[name] <= bars["Input (Non-Toxic Peptides)"], name


def test_the_safe_set_is_still_preferred_when_it_exists(project):
    """Built properly, the set is the honest denominator and stays."""
    cytokine_project(project, **{
        "ifnepitope/ifnepitope/ifnepitope_results.csv": IFN_CSV})
    (project / "inputs" / "safe_peptides.fasta").write_text(
        ">pep1\nACDEFGHIK\n>pep2\nKLMNPQRST\n>pep3\nWYACDEFGH\n>pep9\nAAAAAAAAA\n")
    bars = {r["Category"]: r["Count"]
            for r in figures.load(project, no_counts())["fig9"]["records"]}
    assert bars["Input (Non-Toxic Peptides)"] == 4


# --- a stage with no number is not a stage that produced nothing --------------
# Figure 10 is the attrition through the pipeline, so every bar is read as a
# subset of the one above it. "Antigenic Peptides" came from the Vaxign
# peptide set, and when that set has not been built the count fell to 0 --
# giving a funnel that went 27 strong binders, 0 antigenic, 9 non-allergenic.
# Nothing can be drawn from zero. The module keeps "N/A" and 0 apart
# everywhere else; this is the one place it stopped.

def test_a_stage_with_no_number_is_left_out_rather_than_drawn_as_zero(project):
    (project / "algpred/algpred/algpred_results.csv").write_text(
        "Subject,Prediction\np1,Non-Allergen\np2,Allergen\n")
    rows = figures.load(project, no_counts())["fig10"]["records"]
    names = [r["Category"] for r in rows]
    assert "Antigenic Peptides" not in names
    assert "Non-Allergenic Peptides" in names


def test_a_stage_that_really_produced_nothing_still_shows_its_zero(project):
    """An empty set is a result. Only an absent one is left out."""
    (project / "inputs" / "vaxign_sb_peptides.fasta").write_text("")
    counts = figures.StateManager(project).get_pipeline_counts()
    rows = figures.load(project, counts)["fig10"]["records"]
    bars = {r["Category"]: r["Count"] for r in rows}
    assert bars["Antigenic Peptides"] == 0
