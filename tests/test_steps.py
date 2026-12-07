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

def test_phase_three_covers_steps_one_to_seven():
    assert [s.key for s in steps.ALL] == [
        "upload", "netmhcpan", "netmhciipan", "gibbscluster",
        "deeploc2", "deeptmhmm", "vaxign_ml",
    ]


def test_steps_eight_and_up_are_absent_rather_than_stubbed():
    """A client asking for one should get a 404, not an unrunnable panel."""
    for key in ("algpred", "toxinpred", "il2pred", "il4pred", "ifnepitope",
                "results", "figures"):
        assert steps.by_key(key) is None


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
