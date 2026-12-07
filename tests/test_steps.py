"""The step registry.

These pin the things that were spread across widget arguments in the
Streamlit app and are now one place: the defaults, the on-disk layout, and
the five reasons a run is held back.
"""

import pytest

from veda import steps


def write_fasta(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f">{h}\n{s}\n" for h, s in records))


# --- identity -----------------------------------------------------------------

def test_the_registry_is_all_fourteen_steps_in_order():
    assert [s.key for s in steps.ALL] == [
        "upload", "netmhcpan", "netmhciipan", "gibbscluster",
        "deeploc2", "deeptmhmm", "vaxign_ml",
        "algpred", "toxinpred", "il2pred", "il4pred", "ifnepitope",
        "results", "figures",
    ]


def test_the_labels_number_themselves_in_the_same_order():
    """The label carries the step number and the sidebar sorts by it, so a
    registry reordered without relabelling would renumber the pipeline."""
    for n, step in enumerate(steps.ALL, 1):
        assert step.label.startswith(f"{n}. ")


def test_each_step_points_at_the_next_one_by_its_label():
    for step, following in zip(steps.ALL, steps.ALL[1:]):
        assert step.next_step == following.label
    assert steps.ALL[-1].next_step == ""


def test_the_two_view_pages_run_nothing():
    """Steps 13 and 14 read what the others wrote. A runner on either would
    be a Run button on a page with nothing to run."""
    for key in ("results", "figures"):
        step = steps.by_key(key)
        assert step.kind == "view"
        assert step.runner is None
        assert step.params == ()
    assert [s.key for s in steps.RUNNABLE] == [
        s.key for s in steps.ALL if s.kind != "view"]


def test_every_step_describes_itself_as_json():
    import json
    for step in steps.ALL:
        json.dumps(step.describe())          # raises if anything is not JSON


# --- the defaults that were widget arguments ----------------------------------

def test_class_two_has_its_own_window_defaults():
    """Class I's numbers on class II silently narrows what a run can find."""
    one = {p.name: p for p in steps.by_key("netmhcpan").params}["length"]
    two = {p.name: p for p in steps.by_key("netmhciipan").params}["length"]
    assert (one.minimum, one.default) == (8, 9)
    assert (two.minimum, two.default) == (13, 15)


def test_gibbscluster_keeps_its_slider_defaults():
    params = {p.name: p for p in steps.by_key("gibbscluster").params}
    assert (params["clusters"].minimum, params["clusters"].maximum,
            params["clusters"].default) == (1, 10, 5)
    assert (params["motif_len"].minimum, params["motif_len"].maximum,
            params["motif_len"].default) == (8, 20, 9)


def test_the_thread_default_is_four_or_fewer():
    param = {p.name: p for p in steps.by_key("netmhcpan").params}["threads"]
    assert param.default <= 4


def test_the_sudo_password_never_leaves_the_server():
    param = {p.name: p for p in steps.by_key("vaxign_ml").params}["sudo_password"]
    assert param.secret
    assert param.describe()["default"] is None
    assert steps.defaults(steps.by_key("vaxign_ml"))["sudo_password"] is None


# --- parameters ---------------------------------------------------------------

def test_an_out_of_range_number_is_clamped_not_refused():
    """These came from sliders, where the range was unreachable."""
    step = steps.by_key("gibbscluster")
    assert steps.coerce(step, {"clusters": 99})["clusters"] == 10
    assert steps.coerce(step, {"clusters": -5})["clusters"] == 1


def test_an_unknown_parameter_name_is_refused():
    """Ignoring it would run the tool on its default and look like it worked."""
    with pytest.raises(ValueError, match="no parameter named 'cluster'"):
        steps.coerce(steps.by_key("gibbscluster"), {"cluster": 5})


def test_a_value_outside_a_select_is_refused():
    with pytest.raises(ValueError, match="not one of"):
        steps.coerce(steps.by_key("deeploc2"), {"model": "Medium"})


def test_missing_parameters_fall_back_to_the_defaults():
    got = steps.coerce(steps.by_key("deeploc2"), {})
    assert got == {"model": "Fast", "plot": False}


# --- the on-disk layout is a contract -----------------------------------------

def test_the_double_nesting_is_reproduced(tmp_path):
    """<project>/vaxign/<stem>.result.tsv, and the odd ones below it."""
    step = steps.by_key("vaxign_ml")
    assert steps.folder(step, tmp_path) == tmp_path / "vaxign"
    assert (steps.result_path(step, tmp_path, tmp_path / "master_proteins.fasta")
            == tmp_path / "vaxign" / "master_proteins.result.tsv")


def test_deeptmhmm_results_sit_a_folder_deeper(tmp_path):
    step = steps.by_key("deeptmhmm")
    assert (steps.result_path(step, tmp_path)
            == tmp_path / "deeptmhmm" / "deeptmhmm" / "result.json")


def test_status_and_stop_files_are_where_streamlit_left_them(tmp_path):
    step = steps.by_key("netmhcpan")
    assert steps.status_path(step, tmp_path) == tmp_path / "netmhcpan" / "status.txt"
    assert steps.stop_path(step, tmp_path) == tmp_path / "netmhcpan" / "STOP"
    assert steps.log_path(step, tmp_path) == tmp_path / "netmhcpan" / "NetMHCpan.log"


def test_a_result_named_after_its_input_needs_one(tmp_path):
    with pytest.raises(ValueError, match="named after its input"):
        steps.result_path(steps.by_key("vaxign_ml"), tmp_path)


# --- choosing an input --------------------------------------------------------

def test_inputs_are_offered_best_first(tmp_path):
    step = steps.by_key("gibbscluster")
    write_fasta(tmp_path / "peptide.fasta", [("a", "AAAAAAAAA")])
    write_fasta(tmp_path / "inputs" / "SB_peptides.fasta", [("b", "CCCCCCCCC")])
    # SB_peptides comes before peptide.fasta in the registry's order, and
    # that order is preference, not alphabetical.
    assert steps.available_inputs(step, tmp_path) == [
        "inputs/SB_peptides.fasta", "peptide.fasta"]
    assert steps.resolve_input(step, tmp_path) == tmp_path / "inputs" / "SB_peptides.fasta"


def test_an_arbitrary_path_cannot_be_passed_as_an_input(tmp_path):
    """This value arrives over HTTP."""
    with pytest.raises(ValueError, match="is not one of"):
        steps.resolve_input(steps.by_key("gibbscluster"), tmp_path,
                            "../../etc/passwd")


def test_with_nothing_present_the_fallback_is_named(tmp_path):
    step = steps.by_key("deeploc2")
    assert steps.resolve_input(step, tmp_path) == tmp_path / "master_proteins.fasta"


# --- the five gate reasons ----------------------------------------------------

def test_a_missing_input_is_the_first_thing_said(tmp_path):
    reason = steps.gate_reason(steps.by_key("deeploc2"), tmp_path)
    assert "master_proteins.fasta is not in this project yet" in reason


def test_nothing_in_length_range_says_how_many_there_were(tmp_path):
    step = steps.by_key("netmhcpan")
    write_fasta(tmp_path / "peptide.fasta",
                [("a", "AAA"), ("b", "CC"), ("c", "D")])
    reason = steps.gate_reason(step, tmp_path, {"alleles": ["HLA-A02:01"]})
    assert "None of the 3 sequences" in reason
    assert "at least 8 amino acids" in reason


def test_an_mhc_step_needs_an_allele(tmp_path):
    step = steps.by_key("netmhcpan")
    write_fasta(tmp_path / "peptide.fasta", [("a", "AAAAAAAAA")])
    assert steps.gate_reason(step, tmp_path, {"alleles": []}) \
        == "Choose at least one allele."
    assert steps.gate_reason(step, tmp_path, {"alleles": ["HLA-A02:01"]}) is None


def test_cloud_mode_is_gated_on_consent_and_nothing_else(tmp_path):
    step = steps.by_key("deeptmhmm")
    write_fasta(tmp_path / "master_proteins.fasta", [("a", "AAAAAAAAAAAA")])
    reason = steps.gate_reason(step, tmp_path, {"machine": "cloud"},
                               docker_ok=False)
    assert "sends these sequences to BioLib" in reason
    # Consent given, and Docker's absence is then beside the point: cloud
    # mode does not use it.
    assert steps.gate_reason(step, tmp_path,
                             {"machine": "cloud", "consent": True},
                             docker_ok=False) is None


def test_local_mode_needs_docker_and_asks_no_consent(tmp_path):
    step = steps.by_key("deeptmhmm")
    write_fasta(tmp_path / "master_proteins.fasta", [("a", "AAAAAAAAAAAA")])
    reason = steps.gate_reason(step, tmp_path, {"machine": "local"},
                               docker_ok=False)
    assert reason == "Docker is not available, so this step cannot run."


def test_a_colon_in_the_path_stops_a_containerised_step(tmp_path):
    """The folder problem that reads as a Docker problem."""
    project = tmp_path / "sftp:host=10.0.0.5" / "run"
    write_fasta(project / "master_proteins.fasta", [("a", "AAAAAAAAAAAA")])
    reason = steps.gate_reason(steps.by_key("vaxign_ml"), project,
                               {"organism_type": "g+"}, docker_ok=True)
    assert "contains a colon" in reason
    assert "too many colons" in reason


def test_step_one_with_nothing_uploaded_says_so(tmp_path):
    """It cannot name a missing file the way the others can: there is none."""
    reason = steps.gate_reason(steps.by_key("upload"), tmp_path)
    assert "Nothing to work from yet" in reason
    assert "already in the project folder" in reason


def test_step_one_is_satisfied_by_a_file_in_the_folder(tmp_path):
    (tmp_path / "export.tsv").write_text("Peptide Sequence\tProtein ID\n")
    assert steps.gate_reason(steps.by_key("upload"), tmp_path) is None


def test_the_two_tools_that_cannot_take_one_sequence_say_so(tmp_path):
    """The single-sequence guard, scoped to the tools it is true of.

    Part I lists this as open against all five Raghava tools. Each was run
    on a one-peptide FASTA to find out, and two of the five failed:
    AlgPred with `ValueError: Expected 2D array, got 1D array`, ToxinPred
    with no output file at all. IL2Pred and IL4Pred both produced a correct
    one-row result in half a second.

    So the gate covers two, and the other two are deliberately left alone.
    A guard over all five would refuse two runs that work, which is a worse
    bug than the one it prevents.
    """
    write_fasta(tmp_path / "inputs/safe_peptides.fasta",
                [("p1", "ACDEFGHIKL")])

    for key in ("algpred", "toxinpred"):
        step = steps.by_key(key)
        reason = steps.gate_reason(step, tmp_path, steps.defaults(step))
        assert reason is not None, key
        assert step.tool in reason and "1 sequence" in reason, reason
        assert "at least 2" in reason

    for key in ("il2pred", "il4pred"):
        step = steps.by_key(key)
        assert steps.gate_reason(step, tmp_path,
                                 steps.defaults(step)) is None, key


def test_a_second_sequence_is_enough_for_the_guard(tmp_path):
    write_fasta(tmp_path / "inputs/safe_peptides.fasta",
                [("p1", "ACDEFGHIKL"), ("p2", "MNPQRSTVWY")])
    for key in ("algpred", "toxinpred"):
        step = steps.by_key(key)
        assert steps.gate_reason(step, tmp_path,
                                 steps.defaults(step)) is None, key


def test_the_guard_counts_what_survives_the_length_filter(tmp_path):
    """Two sequences in the file and one the tool will see is still one.

    The filtered copy is what the runner is handed, so counting the file
    would let exactly the failing case through: a 3-mer next to a real
    peptide passes a count of two and reaches AlgPred as a single row.
    """
    write_fasta(tmp_path / "inputs/safe_peptides.fasta",
                [("p1", "ACDEFGHIKL"), ("short", "AC")])
    step = steps.by_key("algpred")
    reason = steps.gate_reason(step, tmp_path, steps.defaults(step))
    assert reason is not None and "1 sequence" in reason, reason


def test_a_step_with_no_runner_is_never_gated(tmp_path):
    """Steps 13 and 14 will be like this: they read results, they do not run."""
    viewer = steps.Step(key="results", label="13. Results", tool="Results",
                        blurb="", kind="view")
    assert steps.gate_reason(viewer, tmp_path) is None


# --- assembling a run ---------------------------------------------------------

def test_each_runner_is_handed_the_input_under_its_own_name(tmp_path):
    write_fasta(tmp_path / "peptide.fasta", [("a", "AAAAAAAAA")])
    write_fasta(tmp_path / "master_proteins.fasta", [("b", "CCCCCCCCCCCC")])

    gibbs = steps.run_kwargs(steps.by_key("gibbscluster"), tmp_path, {})
    assert gibbs["peptide_file"] == tmp_path / "peptide.fasta"

    deeploc = steps.run_kwargs(steps.by_key("deeploc2"), tmp_path, {})
    assert deeploc["fasta_path"] == tmp_path / "master_proteins.fasta"

    tmhmm = steps.run_kwargs(steps.by_key("deeptmhmm"), tmp_path,
                             {"machine": "local"})
    assert tmhmm["fasta_file"] == tmp_path / "master_proteins.fasta"


def test_every_runner_is_given_the_stop_file(tmp_path):
    """Six of the seven never received it, so Stop wrote a file nobody read."""
    write_fasta(tmp_path / "peptide.fasta", [("a", "AAAAAAAAA")])
    write_fasta(tmp_path / "master_proteins.fasta", [("b", "CCCCCCCCCCCC")])
    (tmp_path / "export.tsv").write_text("Peptide Sequence\tProtein ID\n")
    for step in steps.RUNNABLE:
        kwargs = steps.run_kwargs(
            step, tmp_path,
            {"alleles": ["HLA-A02:01"]} if step.kind == "mhc" else {})
        assert kwargs["stop_file"] == steps.stop_path(step, tmp_path), step.key


def test_the_mhc_runner_is_told_which_tool_it_is(tmp_path):
    write_fasta(tmp_path / "peptide.fasta", [("a", "AAAAAAAAA")])
    one = steps.run_kwargs(steps.by_key("netmhcpan"), tmp_path,
                           {"alleles": ["HLA-A02:01"]})
    two = steps.run_kwargs(steps.by_key("netmhciipan"), tmp_path,
                           {"alleles": ["DRB1_0101"]})
    assert one["tool_name"] == "NetMHCpan"
    assert two["tool_name"] == "NetMHCIIpan"
    assert one["output_dir"] == tmp_path / "netmhcpan"
    assert two["output_dir"] == tmp_path / "netmhciipan"


def test_a_blank_sudo_password_is_sent_as_none(tmp_path):
    """Not as "", which `sudo -S` would treat as an empty attempt."""
    write_fasta(tmp_path / "master_proteins.fasta", [("b", "CCCCCCCCCCCC")])
    kwargs = steps.run_kwargs(steps.by_key("vaxign_ml"), tmp_path,
                              {"sudo_password": ""})
    assert kwargs["sudo_password"] is None


def test_the_runner_signature_matches_what_run_kwargs_builds(tmp_path):
    """The one check that catches a drifted signature before a run does."""
    import inspect
    write_fasta(tmp_path / "peptide.fasta", [("a", "AAAAAAAAA")])
    write_fasta(tmp_path / "master_proteins.fasta", [("b", "CCCCCCCCCCCC")])
    (tmp_path / "export.tsv").write_text("Peptide Sequence\tProtein ID\n")
    for step in steps.RUNNABLE:
        kwargs = steps.run_kwargs(
            step, tmp_path,
            {"alleles": ["HLA-A02:01"]} if step.kind == "mhc" else {})
        signature = inspect.signature(step.runner)
        # progress_callback is added by the job manager, not here.
        accepted = set(signature.parameters)
        extra = sorted(set(kwargs) - accepted)
        assert not extra, f"{step.key}: {step.runner.__name__} takes no {extra}"


# --- the input the runner is actually given -----------------------------------

def test_the_filtered_copy_lands_in_the_steps_own_folder(tmp_path):
    write_fasta(tmp_path / "inputs/safe_peptides.fasta",
                [("keep", "ACDEFGHIKL"), ("short", "AC"),
                 ("keep2", "ACDEFGHIKLMN")])
    step = steps.by_key("algpred")
    prepared, kept, total = steps.prepare_input(
        step, tmp_path, tmp_path / "inputs/safe_peptides.fasta")
    assert prepared == tmp_path / "algpred" / "input_filtered.fasta"
    assert (kept, total) == (2, 3)
    assert "short" not in prepared.read_text()


def test_the_filtered_copy_is_what_puts_the_results_where_they_belong(tmp_path):
    """The quirk the module docstring opens with, pinned.

    `pipeline.run_algpred` derives its output directory from the input
    file's parent. Given the filtered copy, the directory it derives is the
    one `result_path` promises -- doubled folder and all. Given the user's
    own `inputs/safe_peptides.fasta` it would write into `inputs/algpred/`
    and the registry would be pointing at a file that was never created.
    """
    write_fasta(tmp_path / "inputs/safe_peptides.fasta",
                [("a", "ACDEFGHIKL")])
    step = steps.by_key("algpred")
    prepared, _, _ = steps.prepare_input(
        step, tmp_path, tmp_path / "inputs/safe_peptides.fasta")

    # What run_algpred does with the path it is handed.
    derived = prepared.parent / "algpred" / "algpred_results.csv"
    assert derived == steps.result_path(step, tmp_path)
    assert derived == tmp_path / "algpred/algpred/algpred_results.csv"


def test_a_step_that_does_not_filter_is_handed_the_file_itself(tmp_path):
    write_fasta(tmp_path / "master_proteins.fasta", [("p", "MKV" * 40)])
    step = steps.by_key("deeploc2")
    prepared, kept, total = steps.prepare_input(
        step, tmp_path, tmp_path / "master_proteins.fasta")
    assert prepared == tmp_path / "master_proteins.fasta"
    assert (kept, total) == (None, None)
    assert not (tmp_path / "deeploc2").exists()


def test_the_two_mhc_minimums_are_not_the_same_number(tmp_path):
    """Class I at 8, class II at 9, as the Streamlit pages filtered them."""
    assert steps.by_key("netmhcpan").min_len == 8
    assert steps.by_key("netmhciipan").min_len == 9

    write_fasta(tmp_path / "peptide.fasta",
                [("eight", "ACDEFGHI"), ("nine", "ACDEFGHIK")])
    for key, kept in (("netmhcpan", 2), ("netmhciipan", 1)):
        _, got, total = steps.prepare_input(steps.by_key(key), tmp_path,
                                            tmp_path / "peptide.fasta")
        assert (got, total) == (kept, 2), key


def test_ifnepitopes_minimum_follows_its_window(tmp_path):
    step = steps.by_key("ifnepitope")
    assert steps.effective_min_len(step, {}) == 8
    assert steps.effective_min_len(step, {"window": 15}) == 15

    write_fasta(tmp_path / "inputs/safe_peptides.fasta",
                [("a", "ACDEFGHIK"), ("b", "ACDEFGHIKLMNOPQ")])
    _, kept, _ = steps.prepare_input(step, tmp_path,
                                     tmp_path / "inputs/safe_peptides.fasta",
                                     {"window": 15})
    assert kept == 1


def test_a_window_from_the_wrong_mode_does_not_reach_the_tool(tmp_path):
    """In predict mode the tool ignores the window -- but this registry uses
    it as the minimum length, so a stale value would silently drop
    peptides."""
    write_fasta(tmp_path / "inputs/safe_peptides.fasta", [("a", "ACDEFGHIK")])
    step = steps.by_key("ifnepitope")
    scan = steps.run_kwargs(step, tmp_path, {"job": 3, "window": 20})
    predict = steps.run_kwargs(step, tmp_path, {"job": 1, "window": 20})
    assert scan["window"] == 20
    assert predict["window"] == 8


def test_the_raghava_runners_are_given_no_output_dir_or_log_file(tmp_path):
    """They derive both from the input's parent. Passing either is a
    TypeError, and the five are the only steps like this."""
    for key in steps.RAGHAVA:
        kwargs = steps.run_kwargs(steps.by_key(key), tmp_path, {})
        assert "output_dir" not in kwargs, key
        assert "log_file" not in kwargs, key


def test_il4pred_is_held_back_when_nothing_is_in_its_range(tmp_path):
    """IL4Pred discards the whole file over one out-of-range peptide, so a
    run with nothing in range is refused rather than attempted."""
    write_fasta(tmp_path / "inputs/safe_peptides.fasta",
                [("whole_protein", "MKV" * 40)])
    why = steps.gate_reason(steps.by_key("il4pred"), tmp_path)
    assert "9-22 amino acids" in why
    assert "whole proteins" in why
